from tkinter import ttk


class VisualisationPage:

    def __init__(self, parent):

        ttk.Label(parent, text="Visualisation", font=("Arial", 18, "bold")).pack(
            pady=20
        )
