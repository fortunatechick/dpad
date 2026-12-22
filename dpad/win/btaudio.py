"""COM interfaces behind the "Connect" button of Windows' own sound settings. Import only on a worker thread."""
import ctypes as c
from ctypes import POINTER, wintypes as w

from comtypes import COMMETHOD, GUID, HRESULT, IUnknown


class KsProperty(c.Structure):
    _fields_ = [("set", GUID), ("id", w.ULONG), ("flags", w.ULONG)]


class IKsControl(IUnknown):
    _iid_ = GUID("{28F54685-06FD-11D2-B27A-00A0C9223196}")
    _methods_ = [COMMETHOD([], HRESULT, "KsProperty", (["in"], POINTER(KsProperty)), (["in"], w.ULONG), (["in"], c.c_void_p),
                           (["in"], w.ULONG), (["in"], POINTER(w.ULONG)))]


class IConnector(IUnknown):
    _iid_ = GUID("{9c2c4058-23f5-41de-877a-df3af236a09e}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetType", (["out"], POINTER(c.c_int))),
        COMMETHOD([], HRESULT, "GetDataFlow", (["out"], POINTER(c.c_int))),
        COMMETHOD([], HRESULT, "ConnectTo", (["in"], POINTER(IUnknown))),
        COMMETHOD([], HRESULT, "Disconnect"),
        COMMETHOD([], HRESULT, "IsConnected", (["out"], POINTER(w.BOOL))),
        COMMETHOD([], HRESULT, "GetConnectedTo", (["out"], POINTER(POINTER(IUnknown)))),
        COMMETHOD([], HRESULT, "GetConnectorIdConnectedTo", (["out"], POINTER(w.LPWSTR))),
        COMMETHOD([], HRESULT, "GetDeviceIdConnectedTo", (["out"], POINTER(w.LPWSTR)))]


class IDeviceTopology(IUnknown):
    _iid_ = GUID("{2A07407E-6497-4A18-9787-32F79BD0D98F}")
    _methods_ = [COMMETHOD([], HRESULT, "GetConnectorCount", (["out"], POINTER(w.UINT))),
                 COMMETHOD([], HRESULT, "GetConnector", (["in"], w.UINT), (["out"], POINTER(POINTER(IConnector))))]


BT_AUDIO = GUID("{7FA06C40-B8F6-4C7E-8556-E8C33A12E54D}")
