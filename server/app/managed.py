"""Private parent pipe. Never accept lifecycle commands over HTTP."""
import asyncio
from http.client import HTTPConnection, HTTPException
import sys
import threading

import qrcode


def run(server, host, port, udp_port):
    url = f"http://{host}:{port}"
    connection = HTTPConnection(host, port, timeout=4)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        if response.getheader("X-SlugGPS") != f"1/{udp_port}":
            raise SystemExit("HTTP port in use or UDP mismatch")
        print("EXTERNAL " + url, flush=True)
        return
    except ConnectionRefusedError:
        pass
    except (OSError, HTTPException) as error:
        raise SystemExit(f"Address unavailable: {error}") from error
    finally:
        connection.close()

    def watch_parent():
        # EOF also covers unexpected game termination.
        if sys.stdin.readline().strip() != "detach":
            server.should_exit = True

    async def serve():
        threading.Thread(target=watch_parent, daemon=True).start()
        task = asyncio.create_task(server.serve())
        try:
            while not server.started and not task.done():
                await asyncio.sleep(.05)
            if task.done():
                return await task
            print("READY " + url, flush=True)
            qr = qrcode.QRCode(border=4)
            qr.add_data(url)
            print("QR " + "".join("1" if v else "0" for row in qr.get_matrix() for v in row), flush=True)
            last = None
            while not task.done():
                clients = server.config.app.state.clients
                if clients != last:
                    print("CLIENTS", clients, flush=True)
                    last = clients
                await asyncio.sleep(.5)
        except BrokenPipeError:
            pass
        await task

    asyncio.run(serve())
