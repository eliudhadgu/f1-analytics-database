"""
db.py - database access helpers (connection, parameterized query/execute, view setup).

All SQL in this project is run through query() / execute(). User-supplied values are
ALWAYS passed as the `params` argument (bound to ? placeholders), never concatenated
into the SQL text, which prevents SQL injection.
"""
import os
import sqlite3


def connect(path):
    """Open the database with foreign keys enforced and name-based row access."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def query(conn, sql, params=()):
    """Run a SELECT with bound parameters and return all rows."""
    return conn.execute(sql, params).fetchall()


def execute(conn, sql, params=()):
    """Run an INSERT/UPDATE/DELETE with bound parameters, commit, return rowcount.
    On any database error (CHECK, foreign key, trigger) roll back and re-raise."""
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.rowcount
    except sqlite3.Error:
        conn.rollback()
        raise


def check_views(conn):
    """Make sure the standings views exist. If they are missing, create them from
    views.sql (kept next to this file) so no sqlite3 command-line tool is needed."""
    have = {r["name"] for r in query(conn, "SELECT name FROM sqlite_master WHERE type='view'")}
    if {"Driver_Standings", "Constructor_Standings"} <= have:
        return
    sql_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "views.sql")
    if os.path.exists(sql_file):
        with open(sql_file) as f:
            conn.executescript(f.read())
        conn.commit()
        print("[i] Created the standings views from views.sql.")
    else:
        print("[!] Standings views are missing and views.sql was not found next to main.py.")
