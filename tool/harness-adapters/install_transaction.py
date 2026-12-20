"""同卷临时文件与可逆切换，跨卷只按相反顺序补偿。"""
import os
import shutil
import stat
import time
import uuid


def replace_once(source, target):
    """仅重试 Windows 暂时拒绝且尚未生效的同一 rename，不重做安装。"""
    for delay in (0.025, 0.075, 0.15, 0.30, None):
        try:
            os.replace(source, target)
            return
        except PermissionError as exc:
            if (delay is None or getattr(exc, "winerror", None) not in (5, 32, 33)
                    or not source.exists() or target.exists()):
                raise
            time.sleep(delay)


def check_plain(path):
    """受管单元内不跟随符号链接、Junction 或其他重解析点。"""
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))):
        raise ValueError("unsupported link or device in managed target: " + path.name)


def tree_files(path):
    check_plain(path)
    if path.is_file():
        yield path
    else:
        for child in sorted(path.iterdir()):
            yield from tree_files(child)


def remove_scratch(path):
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


class Journal:
    """每个替换的原件在全壳通过复核之前保留。失败时保留未能还原的原件路径。"""

    def __init__(self):
        self.actions = []
        self.scratch = []
        self.created = []
        self.warnings = []

    def __enter__(self):
        return self

    def _mkdir(self, directory):
        if not directory.exists():
            self._mkdir(directory.parent)
            directory.mkdir()
            self.created.append(directory)

    def sibling(self, target):
        self._mkdir(target.parent)
        path = target.with_name(".adapter-" + uuid.uuid4().hex)
        self.scratch.append(path)
        return path

    def replace(self, path, staged, undo=None):
        prior = None
        if path.exists():
            check_plain(path)
            prior = self.sibling(path)
            replace_once(path, prior)
        # 即使下一次 rename 失败，原件此时也已加入逆序恢复清单。
        self.actions.append((path, prior, None))
        if staged is not None:
            replace_once(staged, path)
            self.actions[-1] = (path, prior, undo)

    def write(self, path, data, undo=None, check=None):
        staged = self.sibling(path)
        staged.write_bytes(data)
        if staged.read_bytes() != data:
            raise ValueError("staged write did not match: " + path.name)
        if check:
            check()
        self.replace(path, staged, undo)

    def __exit__(self, kind, error, traceback):
        failed = []
        if kind is not None:
            for path, prior, undo in reversed(self.actions):
                try:
                    if undo and undo(path, prior):
                        continue
                    if path.exists():
                        replace_once(path, self.sibling(path))
                    if prior is not None:
                        replace_once(prior, path)
                except (OSError, ValueError, RuntimeError) as failure:
                    failed.append({"target": str(path), "original": str(prior), "error": str(failure)})
        if failed:
            raise RuntimeError("还原未完成，已保留切前原件 " + str(failed)) from error
        for path in reversed(self.scratch):
            try:
                remove_scratch(path)
            except OSError as failure:
                self.warnings.append(str(failure))
        if kind is not None:
            for path in reversed(self.created):
                try:
                    path.rmdir()
                except OSError:
                    pass  # 目录可能已被宿主写入，不移除其内容。
        return False
