"""What CodeLab accepts as an answer, checked before a draft is shown or submitted.

CodeLab compiles the answer inside its own harness (imports + class Harness). Where the text goes depends
on what the question asks for:
  statement   inside main()                 e.g. 20505 "Write a statement that ..."
  expression  inside main(), as a value      e.g. "Write a String literal ..."
  method      inside the class body          e.g. 20504 "Write a complete main method ..."
  program     the whole file, with main      e.g. 20515 "Write a complete program whose class name is Hello"
  class       the whole file, a class        e.g. "Write the definition of a class ..."

CodeLab also declares the variables a question says are given or already declared (20591: "Given an
integer variable drivingAge that has already been declared ..."). Answers must use them, not redeclare
them, and the local compile check treats them as existing.

check_answer() applies format rules, then compiles the exact text in the same context.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from .runner import find_jdk

STATEMENT, EXPRESSION, METHOD, PROGRAM, CLASS = "statement", "expression", "method", "program", "class"

# \s, not a literal space: the lab text can contain non-breaking spaces (e.g. "main\xa0method").
_CUES = {
    STATEMENT: re.compile(r"\bwrite\s+(?:(?:a|an|one|two|three)\s+)?(?:\w+\s+)?statements?\b|\bstatements?\s+that\b"
                          r"|^\s*declare\b|\.\s+declare\b|\bwrite\s+(?:the|a)\s+declaration\b|\bassign\b|\binitiali[sz]e\b"
                          r"|\bwrite\s+(?:the\s+)?code\b|\bwrite\s+(?:a|an)\s+(?:\w+\s+)?loop\b", re.I | re.M),
    EXPRESSION: re.compile(r"\bwrite\s+(?:a|an)\s+(?:\w+\s+){0,2}(?:expression|literal)\b", re.I),
    METHOD: re.compile(r"\bmain\s+method\b|\bwrite\s+(?:a|an|the)\s+(?:complete\s+)?(?:\w+\s+)?method\b"
                       r"|\bdefinition\s+of\s+(?:a|an|the)\s+(?:\w+\s+)?method\b"
                       r"|\bdefine\s+(?:a|an|the)\s+(?:\w+\s+)?method\b|\bmethod\s+header\b|\bheader\s+(?:for|of)\s+(?:a|an|the)\s+(?:\w+\s+)?method\b", re.I),
    PROGRAM: re.compile(r"\bcomplete\s+program\b|\bclass\s+name\s+is\b|\bclass\s+should\s+be\s+named\b"
                        r"|\bforms?\s+a\s+(?:correct\s+|complete\s+|working\s+)?program\b", re.I),
    CLASS: re.compile(r"\bdefinition\s+of\s+(?:a|an|the)\s+class\b|\bwrite\s+(?:a|an|the)\s+class\b", re.I),
}
# Comments and string/char literals, so keyword checks ignore text inside them.
_TOKEN = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|//[^\n]*|/\*.*?\*/", re.S)
_MAIN = re.compile(r"\bpublic\s+static\s+void\s+main\s*\(\s*String\s*(?:\[\s*\]\s*\w+|\.\.\.\s*\w+|\w+\s*\[\s*\])\s*\)")
_ANY_METHOD = re.compile(r"\b[\w<>\[\],]+\s+\w+\s*\([^;{)]*\)\s*(?:throws\s+[\w.,\s]+)?\{")
_CLASS = re.compile(r"\b(?:class|interface|enum|record)\s+\w+")
_IMPORT = re.compile(r"^\s*import\b", re.M)
_TYPES = r"(?:int|long|short|byte|double|float|char|boolean|var|String|[A-Z]\w*(?:<[^>]*>)?(?:\[\])*)"
HARNESS_HEAD = "import java.util.*;\nimport java.io.*;\n\n"
_STOP = {"that", "which", "who", "has", "have", "is", "are", "of", "type", "and", "or", "the", "a", "an",
         "to", "with", "been", "already", "declared", "named", "called", "variable", "variables"}


def expected_format(instructions: str) -> Optional[str]:
    """The answer format the instructions ask for. When they name several, the first one named wins
    ("Write a statement that calls the method ..." is a statement). When they name none ("Assign it the
    value ..."), it is a statement: CodeLab's default exercise is code that runs inside main.
    None only for empty instructions."""
    if not (instructions or "").strip():
        return None
    found = {}
    for fmt, rx in _CUES.items():
        m = rx.search(instructions)
        if m:
            found[fmt] = m.start()
    if PROGRAM in found and CLASS in found:  # "write a class ... complete program": the program wins
        return PROGRAM
    if not found:
        return STATEMENT
    return min(found, key=found.get)


def is_method_header(instructions: str) -> bool:
    return bool(re.search(r"\bheader\b", instructions or "", re.I))


# Java keywords and type words: never variable names (20563 once read "of type boolean" as a variable named boolean).
_JAVA_WORDS = {"abstract", "boolean", "break", "byte", "case", "catch", "char", "class", "continue", "default", "do",
               "double", "else", "enum", "extends", "false", "final", "finally", "float", "for", "if", "implements",
               "import", "instanceof", "int", "interface", "long", "new", "null", "package", "private", "protected",
               "public", "return", "short", "static", "super", "switch", "this", "throw", "throws", "true", "try",
               "void", "while", "var", "string", "integer", "scanner", "printwriter", "object", "array",
               "type", "types", "reference", "references", "method", "variable", "variables"}
# Words that start the next clause ("Given ... variable outfile, write a statement"): they end a list of names.
_CLAUSE_WORDS = {"write", "read", "declare", "assign", "use", "print", "compute", "create", "make", "store", "set",
                 "determine", "find", "return", "then", "so", "give", "change", "update", "add", "call", "open",
                 "indicating", "containing", "representing", "holding", "that", "which", "has", "have", "is", "are",
                 "was", "were", "whose", "where", "with", "for", "in", "to"}
_NOT_NAMES = _STOP | _JAVA_WORDS | _CLAUSE_WORDS | {
    "it", "they", "these", "this", "those", "which", "also", "all", "both", "each", "values", "another", "two",
    "three", "suitably", "properly", "assume", "suppose", "given", "already", "object", "objects"}
# A list of names: "x", "x and y", "x, y, and z".
_LIST = r"([A-Za-z_]\w*(?:\s*,\s*(?:and\s+)?[A-Za-z_]\w*|\s+and\s+[A-Za-z_]\w*)*)"
# Ways a question says CodeLab has already made a variable:
_GIVEN_FORMS = [
    # "the String variable named foreground", "Two int variables, euroSales and asiaSales, ..."
    r"\b(?:variables?\s+(?:named|called)|variables?|named|called),?\s+" + _LIST,
    # "Assume that name has been declared", "x and y have already been declared"
    _LIST + r",?\s+(?:has|have)\s+(?:already\s+)?been\s+(?:declared|defined|initialized|created|assigned)",
    # "stdin is a variable that references a Scanner object"
    r"\b([A-Za-z_]\w*)\s+is\s+(?:a|an)\s+(?:\w+\s+)?(?:variable|object|reference)\b",
    # "isEmpty of type boolean, ..., and numberOfCredits of type int"
    r"\b([A-Za-z_]\w*)\s+of\s+type\b",
]
_TYPE = r"(int|integer|long|short|byte|double|float|boolean|char|character|String|[A-Z]\w*)"


def _given_sentences(instructions: str) -> List[str]:
    # "Assume that firstWord. has already been declared" (a stray period on the page) is one sentence.
    text = re.sub(r"(\w)\.\s+(has|have|is|are)\b", r"\1 \2", instructions or "")
    out = []
    for s in re.split(r"(?<=[.!?])\s+", text):
        # Only the part before the task names given variables: in "Given ... outfile, write a statement that
        # declares a PrintWriter variable named output", output is the answer's to declare, not CodeLab's.
        s = re.split(r"(?:,\s*|^|\s)(?:write|declare|assign|create|read|compute|print)\b", s, maxsplit=1, flags=re.I)[0]
        if re.search(r"\bdeclared\b|\bgiven\b|\bassume\b|\bsuppose\b|\balready\b|\bdefined\b", s, re.I):
            out.append(s)
    return out


def given_names(instructions: str) -> List[str]:
    """Variables the question says are given or already declared (CodeLab declares these itself)."""
    names: List[str] = []
    classes = set(re.findall(r"\bclass\s+(?:named|called)\s+(\w+)", instructions or ""))  # e.g. Arithmetic
    for sentence in _given_sentences(instructions):
        for form in _GIVEN_FORMS:
            for m in re.finditer(form, sentence):
                for tok in re.split(r"\s*,\s*|\s+and\s+|\s+", m.group(1)):
                    if tok and tok.lower() not in _NOT_NAMES and tok not in classes and re.fullmatch(r"[A-Za-z_]\w*", tok):
                        if tok not in names:
                            names.append(tok)
                    elif tok.lower() in _CLAUSE_WORDS:
                        break
    return names


_PRIMITIVE_INIT = {"int": "0", "long": "0", "short": "0", "byte": "0", "double": "0", "float": "0",
                   "boolean": "false", "char": "'a'"}


def _declaration(java_type: str, name: str) -> str:
    t = {"integer": "int", "character": "char"}.get(java_type.lower(), java_type)
    if t in _PRIMITIVE_INIT:
        return f"{t} {name} = {_PRIMITIVE_INIT[t]};"
    if t == "String":
        return f'String {name} = "";'
    if t == "Scanner":
        return f"Scanner {name} = new Scanner(System.in);"
    return f"{t} {name} = null;"  # any other class, e.g. PrintWriter output = null;


def _type_of(name: str, sentence: str) -> Optional[str]:
    """The type the question gives this variable, from the words next to it, or None when it doesn't say."""
    n = re.escape(name)
    item = r"[A-Za-z_]\w*\s*(?:,\s*(?:and\s+)?|\s+and\s+)"
    for pattern in (
            rf"\b{n}\s+of\s+type\s+{_TYPE}\b",                                         # isEmpty of type boolean
            rf"\b{_TYPE}\s+(?:reference\s+)?(?:variables?|objects?),?\s+(?:named\s+|called\s+)?(?:{item})*{n}\b",
            rf"\b{n}\b[^.]*?\b(?:references?|refers\s+to)\s+(?:a|an)\s+{_TYPE}\b",    # stdin ... references a Scanner
            rf"\b{n}\b[^.]*?\bas\s+(?:a|an)\s+{_TYPE}\b",                              # declared as a String variable
    ):
        m = re.search(pattern, sentence)
        if m and m.group(1).lower() not in ("a", "an", "the", "two", "three", "another", "given", "assume"):
            return m.group(1)
    if re.search(r"\bstoring\s+(?:names|words|text|strings)\b", sentence):
        return "String"                                                                  # declared suitably for storing names
    return None


def given_declarations(instructions: str) -> dict:
    """{name: declaration} for the given variables whose type the question states, as CodeLab declares them
    before the answer (e.g. Scanner stdin = new Scanner(System.in); String name = "";). A variable whose type
    the question doesn't state is left out."""
    out = {}
    sentences = _given_sentences(instructions)
    for name in given_names(instructions):
        for sentence in sentences:
            if re.search(rf"\b{re.escape(name)}\b", sentence):
                t = _type_of(name, sentence)
                if t:
                    out[name] = _declaration(t, name)
                    break
    return out


_ARG_TYPES = {"int": "int", "integer": "int", "long": "long", "short": "short", "byte": "byte", "double": "double",
              "float": "float", "boolean": "boolean", "char": "char", "character": "char", "string": "String"}
_COUNTS = {"a": 1, "an": 1, "one": 1, "single": 1, "two": 2, "three": 3, "four": 4}


def _method_signature(desc: str) -> Optional[Tuple[str, List[str]]]:
    """(return type, parameter types) from words like 'accepts a single int argument and returns no value',
    or None when they don't say clearly enough."""
    ret = None
    if re.search(r"\breturns?\s+(?:no(?:thing)?\b|no\s+value)|\bdoes\s+not\s+return\b|\bvoid\b", desc, re.I):
        ret = "void"
    else:
        m = re.search(r"\breturns?\s+(?:a|an|the)?\s*(?:\w+\s+)?\b(int|integer|long|short|byte|double|float|boolean|"
                      r"char|character|String)\b", desc, re.I)
        if m:
            ret = _ARG_TYPES[m.group(1).lower()]
    if ret is None and not re.search(r"\breturn", desc, re.I):
        ret = "void"  # "prints as many stars as ..." with nothing said about a value
    if ret is None:
        return None
    m = re.search(r"\b(?:accepts?|takes?|receives?|has)\b(.*?)(?:\b(?:arguments?|parameters?|params?)\b|$)",
                  re.split(r"\breturns?\b|\bdoes\s+not\s+return\b", desc, maxsplit=1, flags=re.I)[0], re.I)
    if not m:
        return None
    words = m.group(1)
    if re.search(r"\bno\b|\bnothing\b", words, re.I):
        return ret, []
    types = [_ARG_TYPES[t.lower()] for t in re.findall(
        r"\b(int|integer|long|short|byte|double|float|boolean|char|character|String)s?\b", words, re.I)]
    count = next((_COUNTS[w.lower()] for w in re.findall(r"\b\w+\b", words) if w.lower() in _COUNTS), None)
    if len(types) == 1 and count and count > 1:
        types = types * count
    if not types or (count and count != len(types) and len(types) > 1):
        return None
    return ret, types


def given_methods(instructions: str) -> dict:
    """{name: stub} for methods the question says exist ('printStars is a method that accepts a single int
    argument and returns no value ... Assume that printStars is defined in the same class'). CodeLab compiles
    the answer next to the real method; the stub stands in for it here so a call to it compiles."""
    out = {}
    for m in re.finditer(r"\b([A-Za-z_]\w*)\s+is\s+(?:a|an)\s+(?:\w+\s+)?method\b([^.]*)", instructions or ""):
        name = m.group(1)
        if name.lower() in _NOT_NAMES or name in out:
            continue
        sig = _method_signature(m.group(2))
        if sig:
            ret, params = sig
            args = ", ".join(f"{t} p{i}" for i, t in enumerate(params))
            body = "" if ret == "void" else f" return {_PRIMITIVE_INIT.get(ret, 'null')}; "
            out[name] = f"\tstatic {ret} {name}({args}) {{{body}}}\n"
    return out


def described_method_names(instructions: str) -> List[str]:
    """Every name the question calls a method, with or without a readable signature."""
    names = re.findall(r"\b([A-Za-z_]\w*)\s+is\s+(?:a|an)\s+(?:\w+\s+)?method\b", instructions or "")
    names += re.findall(r"\b(?:method|function)s?\s+(?:named|called)\s+([A-Za-z_]\w*)", instructions or "")
    names += re.findall(r"\b([A-Za-z_]\w*)\s+is\s+defined\s+in\s+the\s+same\s+class", instructions or "")
    return [n for n in dict.fromkeys(names) if n.lower() not in _NOT_NAMES]


def _method_stubs(code: str, instructions: str) -> str:
    """Stubs for described methods the answer doesn't define itself."""
    bare = _bare(code)
    return "".join(stub for name, stub in given_methods(instructions).items()
                   if not re.search(rf"\b[\w<>\[\]]+\s+{re.escape(name)}\s*\([^)]*\)\s*\{{", bare))


def uses_keyboard_input(instructions: str) -> bool:
    """Questions that read standard input show samples that mix typed input with output."""
    return bool(re.search(r"\bScanner\b|\bstandard\s+input\b|\bstdin\b|\bkeyboard\b", instructions or "", re.I))


def _bare(code: str) -> str:
    """The code with comments removed and string/char literals blanked."""
    return _TOKEN.sub(lambda m: '""' if m.group(0)[0] in "\"'" else " ", code)


def submission_problem(fmt: str, code: str, instructions: str = "") -> str:
    """Why this text is the wrong kind of answer for the format, or '' if it fits."""
    bare = _bare(code)
    if fmt in (STATEMENT, EXPRESSION, METHOD) and _IMPORT.search(bare):
        return "The answer has an import line. CodeLab adds its own imports, so remove it."
    if fmt in (STATEMENT, EXPRESSION):
        what = "a statement" if fmt == STATEMENT else "an expression"
        if _CLASS.search(bare):
            return (f"The answer has a class declaration. This question asks for {what}: "
                    "write only that, not a class, method or program.")
        if re.search(r"\bvoid\s+\w+\s*\(", bare):
            return f"The answer has a method declaration. This question asks for {what}, so write only that."
        if re.search(r"\b(?:public|private|protected|static)\b", bare):
            return (f"The answer uses public, private or static, which belong to methods and classes. "
                    f"This question asks for {what}, so write only that.")
        for name in given_names(instructions):
            if re.search(rf"\b{_TYPES}\s+{re.escape(name)}\s*(?:=|;|,)", bare):
                return (f"{name} is already declared by the question. Use it without declaring it again "
                        f"(write `{name} = ...;`, with no type in front of it).")
        given = given_declarations(instructions)
        scanners = [n for n, d in given.items() if d.startswith("Scanner ")]
        if scanners and re.search(r"\bnew\s+(?:java\.util\.)?Scanner\b", bare):
            return (f"The question already gives a Scanner named {scanners[0]}. Read input with "
                    f"{scanners[0]} (for example {scanners[0]}.next()); don't create a new Scanner.")
    if fmt == EXPRESSION and bare.rstrip().endswith(";"):
        return "This question asks for an expression, which has no semicolon at the end."
    if fmt == METHOD:
        if _CLASS.search(bare):
            return "The answer has a class declaration. This question asks for a method: write only the method."
        wants_main = re.search(r"\bmain\b", instructions or "") and not is_method_header(instructions)
        if wants_main and not _MAIN.search(bare):
            return "The answer does not contain public static void main(String[] args), the method this question asks for."
        if is_method_header(instructions):
            if not re.fullmatch(r"\s*[\w<>\[\],\s]+\s+\w+\s*\([^)]*\)\s*;?\s*", bare):
                return "This question asks for only a method header, such as `public static int f(int x)`, with no body."
        elif not wants_main and not _ANY_METHOD.search(bare):
            return "The answer has no method definition. This question asks for a method."
    if fmt in (PROGRAM, CLASS):
        if not re.search(r"\bclass\s+\w+", bare):
            return f"The answer has no class declaration. This question asks for a {'complete program' if fmt == PROGRAM else 'class'}."
        if fmt == PROGRAM and not _MAIN.search(bare):
            return "The answer has no main method. This question asks for a complete program."
        named = re.search(r"class\s+(?:name\s+is|should\s+be\s+named|named|called)\s+(\w+)", instructions or "")
        if named and not re.search(rf"\bclass\s+{named.group(1)}\b", bare):
            return f"The question asks for a class named {named.group(1)}, and the answer does not declare it."
    return ""


def harness_text(fmt: str, code: str, instructions: str = "") -> str:
    """The text CodeLab compiles for the answer: like CodeLab, the given variables are declared first
    (Scanner stdin = new Scanner(System.in); String name = "";), so declaring one again fails here too."""
    body = code.rstrip()
    given = "".join(f"\t\t{d}\n" for d in given_declarations(instructions).values())
    stubs = _method_stubs(code, instructions)  # methods the question says are "defined in the same class"
    if fmt == STATEMENT:
        return (HARNESS_HEAD + "class Harness {\n" + stubs + "\tpublic static void main(String [] args) throws Exception {\n"
                + given + body + "\n\t}\n}\n")
    if fmt == EXPRESSION:
        return (HARNESS_HEAD + "class Harness {\n" + stubs + "\tpublic static void main(String [] args) throws Exception {\n"
                + given + "\t\tObject __answer = (\n" + body + "\n\t\t);\n\t}\n}\n")
    if fmt == METHOD:
        if "{" not in body:  # a method header alone: give it a body so it compiles
            body = body.rstrip(";").rstrip() + " { throw new RuntimeException(); }"
        return HARNESS_HEAD + "class Harness {\n" + stubs + body + "\n}\n"
    return code


def runnable_source(ex, code: str) -> Optional[str]:
    """A whole program that runs the answer against the question's sample, or None when the sample can't be
    checked here: keyboard-input samples mix typed input with output, and a given variable of unknown type
    can't be declared."""
    if not ex.examples or uses_keyboard_input(ex.instructions):
        return None
    fmt = expected_format(ex.instructions)
    if fmt == STATEMENT:
        if set(given_names(ex.instructions)) - set(given_declarations(ex.instructions)):
            return None
        if described_method_names(ex.instructions):  # the output comes from a method we only have a stub for
            return None
        return harness_text(STATEMENT, code, ex.instructions).replace("class Harness", "public class Main", 1)
    if fmt == METHOD and _MAIN.search(_bare(code)):
        return HARNESS_HEAD + "public class Main {\n" + code.rstrip() + "\n}\n"
    if fmt == PROGRAM:
        return code
    return None


def _only_given_names_missing(err: str, instructions: str) -> bool:
    """True when every javac error is 'cannot find symbol' for a variable the question mentions,
    i.e. one CodeLab declares itself (20591's drivingAge), or a method it says is defined in the same class."""
    errors = re.findall(r"error: (.*)", err)
    missing = re.findall(r"symbol:\s+(?:variable|method)\s+(\w+)", err)
    if not errors or len(errors) != len(missing) or any(e.strip() != "cannot find symbol" for e in errors):
        return False
    return all(re.search(rf"\b{re.escape(n)}\b", instructions or "") for n in missing)


def compile_in_context(fmt: str, code: str, jdk_bin: str = "", instructions: str = "") -> Tuple[bool, str]:
    """(ok, javac error text). Compiles the answer the way CodeLab wraps it, without running it."""
    jdk = find_jdk(jdk_bin)
    if fmt in (PROGRAM, CLASS):
        m = re.search(r"\bpublic\s+(?:final\s+|abstract\s+)?class\s+(\w+)", code) or re.search(r"\bclass\s+(\w+)", code)
        name = m.group(1) if m else "Main"
    else:
        name = "Harness"
    with tempfile.TemporaryDirectory(prefix="codelab-") as d:
        path = Path(d) / f"{name}.java"
        def javac(text: str) -> Tuple[int, str]:
            path.write_text(text, encoding="utf-8")
            c = subprocess.run([str(jdk / "javac"), "-encoding", "UTF-8", "-d", d, str(path)],
                               capture_output=True, text=True, timeout=60)
            return c.returncode, (c.stderr or c.stdout).strip()

        code_rc, err = javac(harness_text(fmt, code, instructions))
        if code_rc == 0 or _only_given_names_missing(err, instructions):
            return True, ""
        if "is already defined" in err:  # the answer declares a variable CodeLab already declared
            return False, short_javac_error(err)
        declared = given_declarations(instructions)
        stated = all(re.search(rf"\b{re.escape(n)}\s+of\s+type\b", instructions) for n in declared)
        if declared and not stated and fmt in (STATEMENT, EXPRESSION):
            # The declarations are read from the wording and can guess a type wrong. If the answer compiles
            # without them (given names may then be missing), the error was the guess, not the answer.
            # ("x of type double" is stated, not guessed: then the error is the answer's.)
            bare_rc, bare_err = javac(harness_text(fmt, code, "").replace(
                "class Harness {\n", "class Harness {\n" + _method_stubs(code, instructions), 1))
            if bare_rc == 0 or _only_given_names_missing(bare_err, instructions):
                return True, ""
        return False, short_javac_error(err)


def short_javac_error(err: str) -> str:
    """javac's errors without the temporary file path, at most 3 of them, e.g. 'line 7: not a statement'."""
    lines = []
    for m in re.finditer(r"^.*?\.java:(\d+): error: (.*)$", err, re.M):
        lines.append(f"line {m.group(1)}: {m.group(2)}")
    return "; ".join(lines[:3]) if lines else err[-300:]


def check_answer(ex, code: str, jdk_bin: str = "") -> Tuple[bool, str]:
    """(ok, reason). ok means this exact text may be entered for this exercise."""
    if ex.kind == "fill":  # text box(es): one line per box, no Java checks
        boxes = max(1, len(getattr(ex, "answer_names", []) or []))
        lines = code.strip("\n").split("\n") if code.strip() else []
        if len(lines) != boxes or any(not l.strip() for l in lines):
            return False, ("a fill-in answer must be one line of text" if boxes == 1
                           else f"this question has {boxes} answer boxes: give one line for each")
        return True, ""
    if ex.kind == "choice":  # option number(s) that exist on the page
        if len(ex.options) < 2 or not all(ex.options):
            return False, "the answer choices could not all be read"
        m = re.fullmatch(r"\s*(\d+(?:\s*,\s*\d+)*)\s*", code or "")
        if not m:
            return False, "a choice answer must be option number(s), such as 2 or 1,3"
        picks = [int(x) for x in m.group(1).split(",")]
        if any(p < 1 or p > len(ex.options) for p in picks) or len(set(picks)) != len(picks):
            return False, f"option numbers must be distinct and between 1 and {len(ex.options)}"
        if not ex.multi and len(picks) != 1:
            return False, "this question takes exactly one choice"
        return True, ""
    fmt = expected_format(ex.instructions)
    if fmt is None:
        return False, "the expected format is unclear (statement, expression, method, class or program?)"
    problem = submission_problem(fmt, code, ex.instructions)
    if problem:
        return False, problem
    ok, err = compile_in_context(fmt, code, jdk_bin, ex.instructions)
    if not ok:
        return False, "it does not compile the way CodeLab compiles it (" + err + ")"
    return True, ""
