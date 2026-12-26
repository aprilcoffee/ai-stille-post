# Read by gunicorn by itself when started in this folder: gunicorn -b 0.0.0.0:5070 server:app
workers = 1    # one process: the model, the map and the locks live in its memory
threads = 8


def post_worker_init(worker):
    import server
    server.start_background()
