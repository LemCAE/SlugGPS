"""Windows DNS-SD advertisement for explicitly enabled LAN listeners only."""
import ctypes as c
import logging
import socket
from threading import Event

LOG = logging.getLogger("uvicorn.error")
_PENDING = 9506
# Keep native callback arguments alive even when Windows completes after shutdown.
_inflight = set()


def advertise(address, port):
    try:
        return Registration(address, port)
    except (OSError, AttributeError, ValueError) as error:
        LOG.warning("DNS-SD unavailable, use QR or manual address: %s", error)
        return None


class Registration:
    def __init__(self, address, port):
        dns = c.WinDLL("dnsapi")
        self.dns = dns
        ptr, word, integer = c.c_void_p, c.c_ushort, c.c_uint32
        callback = c.WINFUNCTYPE(None, integer, ptr, ptr)

        class Request(c.Structure):
            _fields_ = [("version", integer), ("index", integer), ("instance", ptr),
                        ("complete", callback), ("context", ptr), ("credentials", ptr), ("unicast", integer)]

        ip = integer.from_buffer_copy(socket.inet_aton(address))
        index = integer()
        status = c.windll.iphlpapi.GetBestInterface(ip, c.byref(index))
        if status or not index.value:
            raise OSError("No interface for LAN address")
        make = dns.DnsServiceConstructInstance
        make.argtypes = [c.c_wchar_p, c.c_wchar_p, ptr, ptr, word, word, word, integer, ptr, ptr]
        make.restype = ptr
        host = socket.gethostname().split(".")[0]
        name = f"SlugGPS-{address.replace('.', '-')}-{port}._sluggps._tcp.local"
        instance = make(name, host + ".local", c.byref(ip), None, port, 0, 0, 0, None, None)
        if not instance:
            raise OSError("Cannot construct DNS-SD service")
        self.done = Event()
        self.status = None
        self.request = Request(1, index.value, instance, callback(self.complete))
        _inflight.add(self)
        self.submit(dns.DnsServiceRegister)

    def submit(self, operation):
        self.done.clear()
        status = operation(c.byref(self.request), None)
        if status != _PENDING:
            self.complete(status, None, None)

    def complete(self, status, context, instance):
        self.status = status
        if status:
            LOG.warning("DNS-SD status %s, use QR or manual address", status)
        self.done.set()

    def close(self):
        if not self.done.wait(2):
            return
        if self.status == 0:
            self.submit(self.dns.DnsServiceDeRegister)
            if not self.done.wait(2):
                return
        self.dns.DnsServiceFreeInstance(c.c_void_p(self.request.instance))
        _inflight.discard(self)
