import tkinter as tk
from tkinter import ttk
from ui.analytics_page import AnalyticsPage
from ui.booking_page import BookingPage
from ui.resource_page import ResourcePage
from ui.user_page import UserPage
from ui.visualisation_page import VisualisationPage
from services.dashboard_service import DashboardService


class DashboardPage:

    def __init__(self, root):

        self.root = root

        main_frame = ttk.Frame(root)
        main_frame.pack(fill="both", expand=True)

        self.create_sidebar(main_frame)
        self.create_content(main_frame)

    def create_sidebar(self, parent):

        sidebar = ttk.Frame(parent, width=200)
        sidebar.pack(side="left", fill="y")

        ttk.Label(sidebar, text="MENU", font=("Arial", 14, "bold")).pack(pady=20)

        menu_items = [
            ("Dashboard", self.show_dashboard),
            ("Resources", self.show_resources),
            ("Users", self.show_users),
            ("Bookings", self.show_bookings),
            ("Analytics", self.show_analytics),
            ("Visualisation", self.show_visualisation),
        ]
        for text, command in menu_items:
            ttk.Button(sidebar, text=text, width=20, command=command).pack(pady=5)

    def show_dashboard(self):

        self.clear_content()
        ttk.Label(
            self.content_frame, text="Dashboard", font=("Arial", 18, "bold")
        ).pack(anchor="w")
        self.create_summary_cards()

    def create_content(self, parent):

        self.content_frame = ttk.Frame(parent)
        self.content_frame.pack(
            side="right", fill="both", expand=True, padx=20, pady=20
        )

        ttk.Label(
            self.content_frame, text="Dashboard", font=("Arial", 18, "bold")
        ).pack(anchor="w")

        self.create_summary_cards()

    def create_summary_cards(self):

        cards_frame = ttk.Frame(self.content_frame)
        cards_frame.pack(pady=20)

        cards = [
            ("Resources", DashboardService.get_total_resources()),
            ("Today's Bookings", 0),
            ("Available Now", 0),
            ("Users", DashboardService.get_total_users()),
        ]

        for i, (title, value) in enumerate(cards):

            card = ttk.LabelFrame(cards_frame, text=title, padding=20)

            card.grid(row=0, column=i, padx=10)

            ttk.Label(card, text=value, font=("Arial", 20, "bold")).pack()

    def clear_content(self):

        for widget in self.content_frame.winfo_children():
            widget.destroy()

    def show_resources(self):
        self.clear_content()
        ResourcePage(self.content_frame)

    def show_users(self):
        self.clear_content()
        UserPage(self.content_frame)

    def show_bookings(self):

        self.clear_content()
        BookingPage(self.content_frame)

    def show_analytics(self):

        self.clear_content()
        AnalyticsPage(self.content_frame)

    def show_visualisation(self):

        self.clear_content()
        VisualisationPage(self.content_frame)
