from app import create_app

app = create_app()

if __name__ == "__main__":
    # debug=False hides code, stack traces, and the debugger console
    # from anyone who triggers an error. use_reloader keeps auto-restart on save.
    app.run(host="0.0.0.0", port=8000, debug=False, use_reloader=True)