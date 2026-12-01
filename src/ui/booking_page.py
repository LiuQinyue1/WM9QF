from tkinter import ttk


class BookingPage:

    def __init__(self, parent):

        ttk.Label(parent, text="Booking Management", font=("Arial", 18, "bold")).pack(
            pady=20
        )
