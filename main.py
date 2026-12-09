#!/usr/bin/env python3
"""
F1 Fan Analytics Database - command-line application (CSE 111, Checkpoint 3)

Run:  python3 main.py [path/to/database.sqlite3]

Project layout:
  main.py        menu table and main loop (this file)
  fan_menu.py    fan options 1-6
  admin_menu.py  admin options 7-9
  queries.py     read-only SQL query functions (no input/print)
  ui.py          prompts, table printing, search-then-pick helpers
  db.py          connection, parameterized query/execute, view setup
  views.sql      Driver_Standings and Constructor_Standings views

Design rules used throughout:
  * Every SQL statement lives inside a function; the user never sees SQL.
  * User input is ONLY passed to SQLite as bound parameters (the ? placeholders),
    never concatenated into the SQL text. This prevents SQL injection.
"""
import sqlite3
import sys


from db import check_views, connect
from fan_menu import (opt_compare_teammates, opt_constructor_standings, opt_driver_at_circuit,
                      opt_driver_standings, opt_search, opt_team_history)
from admin_menu import opt_add_result, opt_delete_result, opt_update_result
from ui import ask

DB_PATH = sys.argv[1] if len(sys.argv) > 1 else "f1.sqlite3"


MENU = [
    ("FAN", [
        ("1", "Search drivers, teams, circuits", opt_search),
        ("2", "Driver standings", opt_driver_standings),
        ("3", "Constructor standings", opt_constructor_standings),
        ("4", "Driver performance at a circuit", opt_driver_at_circuit),
        ("5", "Compare two teammates", opt_compare_teammates),
        ("6", "Team engine and sponsor history", opt_team_history),
    ]),
    ("ADMIN", [
        ("7", "Add a race result", opt_add_result),
        ("8", "Correct a race result", opt_update_result),
        ("9", "Delete a race result", opt_delete_result),
    ]),
]


ACTIONS = {key: fn for _, items in MENU for key, _, fn in items}


def print_menu():
    print("\n=== F1 Fan Analytics ===")
    for section, items in MENU:
        print(f"-- {section} --")
        for key, text, _ in items:
            print(f"  {key}. {text}")
    print("  0. Quit")


def main():
    conn = connect(DB_PATH)
    check_views(conn)
    while True:
        print_menu()
        try:
            choice = ask("\nChoose an option: ")
            if choice == "0":
                break
            action = ACTIONS.get(choice)
            if action is None:
                print("  Please choose a number from the menu.")
                continue
            print()
            action(conn)
        except sqlite3.Error as e:            # constraint / trigger / SQL errors: report, keep running
            print(f"  Database error: {e}")
        except (EOFError, KeyboardInterrupt):
            print()
            break
    conn.close()
    print("Goodbye!")


if __name__ == "__main__":
    main()