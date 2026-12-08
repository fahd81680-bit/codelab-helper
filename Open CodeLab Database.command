#!/bin/sh
# Opens the CodeLab database: in DB Browser for SQLite if it is installed, otherwise in sqlite3 here.
DB="$HOME/Library/Application Support/CodeLab Assistant/data/codelab.db"
if [ ! -f "$DB" ]; then
  echo "No database yet. It is created on your first auto run with the updated extension."
  exit 0
fi
if open -Ra "DB Browser for SQLite" 2>/dev/null; then
  open -a "DB Browser for SQLite" "$DB"
else
  echo "Opening the database in sqlite3. Type .quit to leave."
  echo "Tip: DB Browser for SQLite (https://sqlitebrowser.org/dl/) gives you tables you can click through."
  echo
  sqlite3 -cmd ".headers on" -cmd ".mode column" "$DB"
fi
