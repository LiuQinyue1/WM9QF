import tkinter as tk

from ui.login_page import LoginPage
from ui.dashboard_page import DashboardPage


class App:

    def __init__(self, root):

        self.root = root

        self.root.title("University Resource Booking System")

        self.root.geometry("1200x700")

        LoginPage(root, self.show_dashboard)

    def show_dashboard(self):

        DashboardPage(self.root)


if __name__ == "__main__":

    root = tk.Tk()

    app = App(root)

    root.mainloop()
