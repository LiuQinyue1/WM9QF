from tkinter import ttk


class UserPage:

    def __init__(self, parent):

        ttk.Label(parent, text="User Management", font=("Arial", 18, "bold")).pack(
            pady=20
        )
