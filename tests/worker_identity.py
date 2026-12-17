"""Independent launcher/interpreter identity for real synthetic worker processes."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys
import time


class _ProcessEntry(ctypes.Structure):
    _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                ('th32ProcessID', wintypes.DWORD), ('th32DefaultHeapID', ctypes.c_size_t),
                ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', wintypes.LONG),
                ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260)]


def _windows_kernel():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    declarations = {
        'CreateToolhelp32Snapshot': ((wintypes.DWORD, wintypes.DWORD), wintypes.HANDLE),
        'Process32FirstW': ((wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)), wintypes.BOOL),
        'Process32NextW': ((wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)), wintypes.BOOL),
        'OpenProcess': ((wintypes.DWORD, wintypes.BOOL, wintypes.DWORD), wintypes.HANDLE),
        'CloseHandle': ((wintypes.HANDLE,), wintypes.BOOL),
        'QueryFullProcessImageNameW': ((wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                       ctypes.POINTER(wintypes.DWORD)), wintypes.BOOL),
        'GetProcessTimes': ((wintypes.HANDLE, *(ctypes.POINTER(wintypes.FILETIME),) * 4), wintypes.BOOL),
    }
    for name, (arguments, returned) in declarations.items():
        getattr(kernel, name).argtypes = arguments
        getattr(kernel, name).restype = returned
    return kernel


def _windows_parents(kernel):
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = _ProcessEntry(dwSize=ctypes.sizeof(_ProcessEntry))
        if not kernel.Process32FirstW(snapshot, ctypes.byref(entry)):
            raise ctypes.WinError(ctypes.get_last_error())
        parents = {entry.th32ProcessID: entry.th32ParentProcessID}
        while kernel.Process32NextW(snapshot, ctypes.byref(entry)):
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
        if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES is the successful end of enumeration.
            raise ctypes.WinError(ctypes.get_last_error())
        return parents
    finally:
        kernel.CloseHandle(snapshot)


def _windows_birth(kernel, handle):
    times = [wintypes.FILETIME() for _ in range(4)]
    if not kernel.GetProcessTimes(handle, *(ctypes.byref(stamp) for stamp in times)):
        raise ctypes.WinError(ctypes.get_last_error())
    return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


def _windows_image(kernel, handle):
    filename = ctypes.create_unicode_buffer(32768)
    length = wintypes.DWORD(len(filename))
    if not kernel.QueryFullProcessImageNameW(handle, 0, filename, ctypes.byref(length)):
        raise ctypes.WinError(ctypes.get_last_error())
    return filename.value


def _windows_process(kernel, pid, parent):
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return {'pid': pid, 'parent_pid': parent, 'birth_ticks': _windows_birth(kernel, handle),
                'executable': _windows_image(kernel, handle)}
    finally:
        kernel.CloseHandle(handle)


def _posix_process(pid):
    fields = subprocess.check_output(['ps', '-p', str(pid), '-o', 'ppid=', '-o', 'lstart=', '-o', 'comm='],
                                     text=True).strip().split(maxsplit=6)
    executable = str(Path(f'/proc/{pid}/exe').resolve()) if Path('/proc').is_dir() else fields[6]
    return {'pid': pid, 'parent_pid': int(fields[0]), 'executable': executable,
            'birth_ticks': int(time.mktime(time.strptime(' '.join(fields[1:6]))))}


def _snapshot(pids):
    if os.name != 'nt':
        return {pid: _posix_process(pid) for pid in pids}
    kernel = _windows_kernel()
    parents = _windows_parents(kernel)
    selected = {pid for pid, parent in parents.items() if pid in pids or parent in pids}
    return {pid: _windows_process(kernel, pid, parents[pid]) for pid in selected}


def _same_executable(left, right):
    return os.path.normcase(str(Path(left).resolve())) == os.path.normcase(str(Path(right).resolve()))


def _child_identity(parent, child, executable):
    assert child['parent_pid'] == parent['pid'], f'Process is not the exact direct child: {parent}, {child}'
    assert child['birth_ticks'] >= parent['birth_ticks'], f'Child predates its alleged parent: {parent}, {child}'
    assert _same_executable(child['executable'], executable), f'Unexpected child executable: {child}, {executable}'


def _interpreter_identity(launcher, interpreter, executable):
    assert _same_executable(interpreter['executable'], executable), f'Unexpected interpreter executable: {interpreter}'
    if interpreter['pid'] != launcher['pid']:
        assert os.name == 'nt', 'Only the observed Windows redirector may have a separate interpreter PID'
        _child_identity(launcher, interpreter, executable)


def worker_tree_identity(process, lease, invocation):
    assert process.poll() is None, 'Identity must be captured while the owned launcher is running'
    pids = {process.pid, lease['worker_pid'], lease['child_pid'], invocation['pid']}
    snapshot = _snapshot(pids)
    launcher, worker, native, interpreter = (snapshot[pid] for pid in
        (process.pid, lease['worker_pid'], lease['child_pid'], invocation['pid']))
    expected_launcher = process.args[0]
    expected_interpreter = sys._base_executable if os.name == 'nt' else sys.executable
    assert _same_executable(launcher['executable'], expected_launcher), f'Unexpected launcher executable: {launcher}'
    if os.name == 'nt':
        assert launcher['birth_ticks'] == _windows_birth(_windows_kernel(), int(process._handle)), 'Launcher PID was reused'
    _interpreter_identity(launcher, worker, expected_interpreter)
    _child_identity(worker, native, expected_launcher)
    _interpreter_identity(native, interpreter, expected_interpreter)
    return {'launcher': launcher, 'worker': worker, 'native_launcher': native, 'native_interpreter': interpreter,
            'expected_launcher_executable': expected_launcher, 'expected_interpreter_executable': expected_interpreter,
            'owned_pids': sorted(pids), 'command': list(process.args), 'lease': dict(lease)}


def descendant_tree_identity(execution, descendant_pid):
    deadline = time.monotonic() + 5
    while True:
        snapshot = _snapshot({*execution['owned_pids'], descendant_pid})
        descendant = snapshot[descendant_pid]
        _child_identity(execution['native_interpreter'], descendant, execution['expected_launcher_executable'])
        if _same_executable(descendant['executable'], execution['expected_interpreter_executable']):
            interpreter = descendant
            break
        children = [record for record in snapshot.values() if record['parent_pid'] == descendant_pid]
        if children:
            assert len(children) == 1, f'Descendant redirector has ambiguous interpreter ownership: {children}'
            interpreter = children[0]
            _interpreter_identity(descendant, interpreter, execution['expected_interpreter_executable'])
            break
        if time.monotonic() >= deadline:
            raise AssertionError('Descendant redirector did not start its actual interpreter')
        time.sleep(.01)
    return {**execution, 'descendant_launcher': descendant, 'descendant_interpreter': interpreter,
            'owned_pids': sorted({*execution['owned_pids'], descendant_pid, interpreter['pid']})}
