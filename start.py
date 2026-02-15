import webbrowser
import threading
import time
import app

def open_browser():
    time.sleep(2)
    webbrowser.open("http://127.0.0.1:5000")

threading.Thread(target=open_browser).start()

app.app.run(host="127.0.0.1", port=5000)
