"""Single background task with durable logs and owned-process cancellation."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import uuid

import filmdub as f


class ProcessTree:
    def __init__(self):
        self.handle = None
        if os.name == 'nt':
            class BASIC(ctypes.Structure):
                _fields_ = [('per_process', ctypes.c_int64), ('per_job', ctypes.c_int64),
                    ('flags', wintypes.DWORD), ('min_working', ctypes.c_size_t), ('max_working', ctypes.c_size_t),
                    ('active', wintypes.DWORD), ('affinity', ctypes.c_size_t), ('priority', wintypes.DWORD), ('scheduling', wintypes.DWORD)]
            class IO(ctypes.Structure):
                _fields_ = [(name, ctypes.c_uint64) for name in ('read_ops', 'write_ops', 'other_ops', 'read_bytes', 'write_bytes', 'other_bytes')]
            class EXTENDED(ctypes.Structure):
                _fields_ = [('basic', BASIC), ('io', IO), ('process_memory', ctypes.c_size_t),
                    ('job_memory', ctypes.c_size_t), ('peak_process', ctypes.c_size_t), ('peak_job', ctypes.c_size_t)]
            self.api = ctypes.WinDLL('kernel32', use_last_error=True)
            self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            self.api.CreateJobObjectW.restype = wintypes.HANDLE
            self.api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            self.api.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            self.api.CloseHandle.argtypes = [wintypes.HANDLE]
            self.handle = self.api.CreateJobObjectW(None, None)
            info = EXTENDED()
            info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not self.handle or not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                self.close()
                raise OSError('Cannot establish owned Windows process tree')

    def assign(self, process):
        if self.handle and not self.api.AssignProcessToJobObject(self.handle, wintypes.HANDLE(int(process._handle))):
            raise OSError('Cannot assign process to Windows job; no pipeline command started')

    def stop(self, process):
        if self.handle:
            self.api.TerminateJobObject(self.handle, 130)
        elif process and process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


class TaskRunner:
    def __init__(self, directory, lock=None):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = lock or threading.RLock()
        self.current = None
        self.process = self.tree = self.thread = None
        for path in self.directory.glob('*.json'):
            value = f.read_json(path)
            if value['status'] in ('running', 'stopping'):
                value.update(status='interrupted', ended=time.time())
                f.atomic_json(path, value)

    def busy(self):
        return bool(self.current and self.current['status'] in ('running', 'stopping'))

    def start(self, name, commands, context):
        with self.lock:
            if self.busy():
                raise ValueError('Another task is running. Wait or stop it first.')
            task = {'id': uuid.uuid4().hex, 'name': name, 'status': 'running', 'started': time.time(), 'context': context}
            self.current = task
            f.atomic_json(self.directory/(task['id']+'.json'), task)
            self.thread = threading.Thread(target=self._run, args=(task, commands), daemon=True)
            self.thread.start()
            return dict(task)

    def _run(self, task, commands):
        path = self.directory/(task['id']+'.log')
        code = None
        try:
            with path.open('w', encoding='utf-8') as log:
                with self.lock:
                    if task['status'] == 'stopping':
                        return
                    self.tree = ProcessTree()
                    # The worker waits on stdin until assignment to the kill-on-close job.
                    self.process = subprocess.Popen([sys.executable, '-B', '-X', 'utf8', __file__, '--worker'],
                        cwd=f.ROOT, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                        env={**os.environ, 'PYTHONUNBUFFERED': '1', 'PYTHONUTF8': '1'},
                        start_new_session=os.name != 'nt',
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    try:
                        self.tree.assign(self.process)
                        self.process.stdin.write(json.dumps(commands).encode('utf-8'))
                        self.process.stdin.close()
                    except BaseException:
                        self.process.kill()
                        self.process.wait()
                        raise
                code = self.process.wait()
        except Exception as exc:
            with path.open('a', encoding='utf-8') as log:
                log.write('\n'+str(exc)+'\n')
        finally:
            with self.lock:
                if self.tree:
                    self.tree.close()
                task.update(status='cancelled' if task['status'] == 'stopping' else ('succeeded' if code == 0 else 'failed'),
                            exit_code=code, ended=time.time())
                f.atomic_json(self.directory/(task['id']+'.json'), task)
                self.process = self.tree = None

    def stop(self):
        with self.lock:
            if self.busy():
                self.current['status'] = 'stopping'
                if self.tree:
                    self.tree.stop(self.process)

    def close(self):
        self.stop()
        if self.thread:
            self.thread.join(timeout=15)

    def status(self):
        with self.lock:
            task = dict(self.current) if self.current else None
            if task:
                path = self.directory/(task['id']+'.log')
                if path.exists():
                    with path.open('rb') as stream:
                        stream.seek(max(0, path.stat().st_size-32000))
                        task['log'] = stream.read().decode('utf-8', errors='replace')
            return task


if __name__ == '__main__' and sys.argv[1:] == ['--worker']:
    commands = json.loads(sys.stdin.buffer.read())
    for index, command in enumerate(commands):
        print(f'[film-ui] Step {index+1}/{len(commands)}: '+subprocess.list2cmdline(command), flush=True)
        result = subprocess.run(command, cwd=f.ROOT)
        if result.returncode:
            raise SystemExit(result.returncode)
    print('[film-ui] Completed. Review the outputs before the next stage.', flush=True)
