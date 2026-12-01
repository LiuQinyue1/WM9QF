from tkinter import ttk


class ResourcePage:

    def __init__(self, parent):

        ttk.Label(parent, text="Resource Management", font=("Arial", 18, "bold")).pack(
            pady=20
        )

        ttk.Label(parent, text="Resource page coming soon...").pack()
