import tkinter as tk
import sqlite3
from tkinter import ttk, messagebox


class LoginPage:

    def __init__(self, root, login_success_callback):
        self.root = root
        self.login_success_callback = login_success_callback

        self.frame = ttk.Frame(root, padding=30)
        self.frame.pack(expand=True)

        title = ttk.Label(
            self.frame,
            text="University Resource Booking System",
            font=("Arial", 18, "bold"),
        )
        title.grid(row=0, column=0, columnspan=2, pady=20)

        ttk.Label(self.frame, text="Username").grid(
            row=1, column=0, sticky="w", pady=10
        )

        self.username_entry = ttk.Entry(self.frame, width=30)
        self.username_entry.grid(row=1, column=1)

        ttk.Label(self.frame, text="Password").grid(
            row=2, column=0, sticky="w", pady=10
        )

        self.password_entry = ttk.Entry(self.frame, width=30, show="*")
        self.password_entry.grid(row=2, column=1)
        self.password_entry.bind("<Return>", self.login_by_enter)

        login_btn = ttk.Button(self.frame, text="Login", command=self.login)
        login_btn.grid(row=3, column=0, columnspan=2, pady=20)

    def login_by_enter(self, event):
        self.login()

    def login(self):

        username = self.username_entry.get()
        password = self.password_entry.get()

        conn = sqlite3.connect("database/wm9qf_group.sqlite")
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT password_hash
            FROM user_info
            WHERE user_name = ?
            AND is_active = 1
            """,
            (username,),
        )
        user = cursor.fetchone()
        conn.close()

        if user and user[0] == password:
            self.frame.destroy()
            self.login_success_callback()
        else:
            messagebox.showerror("Login Failed", "Invalid username or password.")
