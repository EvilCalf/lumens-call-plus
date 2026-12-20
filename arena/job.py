"""Own the spectator's Windows process tree, including frozen rollout workers."""
import ctypes as ct
from ctypes import wintypes as w
import time


class BasicLimits(ct.Structure):
    _fields_ = [('process_time', ct.c_int64), ('job_time', ct.c_int64),
                ('flags', w.DWORD), ('min_ws', ct.c_size_t), ('max_ws', ct.c_size_t),
                ('process_limit', w.DWORD), ('affinity', ct.c_size_t),
                ('priority', w.DWORD), ('scheduling', w.DWORD)]


class ExtendedLimits(ct.Structure):
    _fields_ = [('basic', BasicLimits), ('io', ct.c_uint64 * 6),
                ('memory', ct.c_size_t * 4)]


class Accounting(ct.Structure):
    _fields_ = [('time', ct.c_int64 * 4), ('page_faults', w.DWORD),
                ('total', w.DWORD), ('active', w.DWORD), ('terminated', w.DWORD)]


class ProcessJob:
    def __init__(self):
        k = ct.WinDLL('kernel32', use_last_error=True)
        self.create = self._bind(k.CreateJobObjectW, w.HANDLE, ct.c_void_p, w.LPCWSTR)
        self.assign = self._bind(k.AssignProcessToJobObject, w.BOOL, w.HANDLE, w.HANDLE)
        self.set_info = self._bind(k.SetInformationJobObject, w.BOOL, w.HANDLE, ct.c_int,
                                   ct.c_void_p, w.DWORD)
        self.query = self._bind(k.QueryInformationJobObject, w.BOOL, w.HANDLE, ct.c_int,
                                ct.c_void_p, w.DWORD, ct.c_void_p)
        self.terminate_job = self._bind(k.TerminateJobObject, w.BOOL, w.HANDLE, w.UINT)
        self.close_handle = self._bind(k.CloseHandle, w.BOOL, w.HANDLE)
        self.handle = self.create(None, None)
        if not self.handle:
            raise ct.WinError(ct.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.set_info(self.handle, 9, ct.byref(limits), ct.sizeof(limits)):
            error = ct.WinError(ct.get_last_error())
            self.close()
            raise error

    @staticmethod
    def _bind(function, restype, *args):
        function.restype = restype
        function.argtypes = args
        return function

    def add(self, proc):
        if not self.assign(self.handle, int(proc._handle)):
            raise ct.WinError(ct.get_last_error())

    def terminate(self):
        if not self.terminate_job(self.handle, 1):
            raise ct.WinError(ct.get_last_error())

    def counts(self):
        data = Accounting()
        if not self.query(self.handle, 1, ct.byref(data), ct.sizeof(data), None):
            raise ct.WinError(ct.get_last_error())
        return data.total, data.active

    def wait_empty(self, timeout=8):
        deadline = time.monotonic() + timeout
        while True:
            total, active = self.counts()
            if not active:
                return total, active
            if time.monotonic() >= deadline:
                raise TimeoutError('观战工作进程未能及时退出')
            time.sleep(.025)

    def close(self):
        if self.handle:
            self.close_handle(self.handle)
            self.handle = None
