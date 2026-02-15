import threading
import webview
import app   # اسم ملف Flask

def start():
    app.app.run(host="127.0.0.1", port=5000)

threading.Thread(target=start, daemon=True).start()

webview.create_window(
    "Task Reminder",
    "http://127.0.0.1:5000"
)

webview.start()
