
import psutil
import os


def get_system_status():

    # CPU usage
    cpu = psutil.cpu_percent(interval=1)

    # RAM usage
    ram = psutil.virtual_memory()

    # Storage usage
    disk = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")

    # Battery information
    battery = psutil.sensors_battery()

    return {
        "cpu_usage": f"{cpu}%",
        "ram_usage": f"{ram.percent}%",
        "total_ram": f"{ram.total / (1024 ** 3):.2f} GB",
        "disk_usage": f"{disk.percent}%",
        "free_storage": f"{disk.free / (1024 ** 3):.2f} GB",
        "battery": f"{battery.percent}%" if battery else "Unavailable",
        "charging": battery.power_plugged if battery else None
    }


# Test system monitoring
if __name__ == "__main__":

    status = get_system_status()

    for key, value in status.items():
        print(f"{key}: {value}")
