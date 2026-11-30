"""Start the portal:  python run.py   then open http://127.0.0.1:5050"""
import os

from portal import create_app

app = create_app()

if __name__ == "__main__":
    # 5050 avoids macOS AirPlay, which already uses port 5000.
    port = int(os.environ.get("PORT", "5050"))
    app.run(host="127.0.0.1", port=port, debug=os.environ.get("FLASK_DEBUG", "1") == "1")
