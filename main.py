import sys
from PySide6.QtWidgets import QApplication
from ui import JarbaiUI


def main():

    # Initialize desktop application
    app = QApplication(sys.argv)

    app.setApplicationName("Jarbai AI")

    # Launch futuristic interface
    window = JarbaiUI()
    window.show()

    # Keep the application running
    sys.exit(app.exec())


if __name__ == "__main__":
    main()