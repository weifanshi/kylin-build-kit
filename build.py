# -*- coding: utf-8 -*-
"""Kylin V10 x86_64 / ARM64 portable build driver.

Run from this directory after copying VM images and source projects.
Only standard-library Python and the system `ssh`, `scp`, `tar` are required.
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))


def load_config(path):
    with open(path, 'r', encoding='utf-8') as handle:
        cfg = json.load(handle)
    cfg.setdefault('vm', {})
    cfg.setdefault('projects', {})
    return cfg


def check_config(cfg):
    errors = []
    for name, project in cfg.get('projects', {}).items():
        for key in ('source', 'spec', 'binary', 'package_name'):
            if not project.get(key):
                errors.append('projects.%s.%s 不能为空' % (name, key))
        if not os.path.isdir(project.get('source', '')):
            errors.append('projects.%s.source 不存在：%s' % (name, project.get('source')))
    for arch, vm in cfg.get('vm', {}).items():
        for key in ('qemu', 'image', 'port'):
            if not vm.get(key):
                errors.append('vm.%s.%s 不能为空' % (arch, key))
        if not os.path.isfile(vm.get('qemu', '')):
            errors.append('vm.%s.qemu 不存在：%s' % (arch, vm.get('qemu')))
        if not os.path.isfile(vm.get('image', '')):
            errors.append('vm.%s.image 不存在：%s' % (arch, vm.get('image')))
    return errors


def ssh_base(vm, cfg):
    ssh = cfg.get('ssh', {})
    return [
        'ssh', '-p', str(vm['port']), '-i', ssh.get('key', ''),
        '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
        '-o', 'ConnectTimeout=5', '%s@%s' % (ssh.get('user', 'builder'), ssh.get('host', '127.0.0.1')),
    ]


def scp_base(vm, cfg):
    ssh = cfg.get('ssh', {})
    return [
        'scp', '-P', str(vm['port']), '-i', ssh.get('key', ''),
        '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
    ]


def wait_ssh(vm, cfg, timeout=180):
    command = ssh_base(vm, cfg) + ['echo ready']
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            result = subprocess.run(command, capture_output=True, timeout=10)
            if result.returncode == 0:
                return True
        except Exception:
            pass
        time.sleep(3)
    return False


def qemu_command(arch, vm):
    command = [vm['qemu']]
    if arch == 'arm':
        command += ['-M', 'virt', '-cpu', 'cortex-a72']
    if vm.get('qemu_data'):
        command += ['-L', vm['qemu_data']]
    command += ['-m', str(vm.get('memory', 4096)), '-smp', str(vm.get('smp', 4))]
    if arch == 'arm':
        command += ['-drive', 'file=%s,format=%s,if=virtio' % (vm['image'], vm.get('format', 'qcow2'))]
        command += ['-netdev', 'user,id=n1,hostfwd=tcp::%s-:22' % vm['port']]
        command += ['-device', 'virtio-net-pci,netdev=n1']
        command += ['-bios', vm['bios']]
    else:
        command += ['-drive', 'file=%s,format=%s,media=disk' % (vm['image'], vm.get('format', 'qcow2'))]
        command += ['-netdev', 'user,id=n1,hostfwd=tcp::%s-:22' % vm['port']]
        command += ['-device', '%s,netdev=n1' % vm.get('nic', 'e1000')]
        command += ['-display', 'none']
    if vm.get('serial'):
        command += ['-serial', 'file:%s' % vm['serial']]
    return command


def start_vm(arch, vm):
    os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
    log_path = os.path.join(ROOT, 'logs', 'qemu_%s.log' % arch)
    log = open(log_path, 'ab')
    proc = subprocess.Popen(qemu_command(arch, vm), stdout=log, stderr=log,
                            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0)
    return proc, log


def source_tar(project, destination):
    source = project['source']
    exclude = ['--exclude=.git', '--exclude=build', '--exclude=dist*', '--exclude=__pycache__',
               '--exclude=*.pyc']
    subprocess.run(['tar'] + exclude + ['-czf', destination, '-C', source, '.'], check=True)


def remote_build(arch, vm, project, cfg):
    user = cfg.get('ssh', {}).get('user', 'builder')
    home = '/home/' + user
    name = project.get('remote_dir') or ('kylin-' + os.path.basename(project['source']))
    remote = home + '/kylin-builds/' + name
    archive_remote = home + '/kylin-builds-source.tar.gz'
    ssh = ssh_base(vm, cfg)
    scp = scp_base(vm, cfg)
    ssh_user_host = '%s@%s' % (user, cfg.get('ssh', {}).get('host', '127.0.0.1'))
    with tempfile.TemporaryDirectory() as temp:
        archive = os.path.join(temp, 'source.tar.gz')
        source_tar(project, archive)
        subprocess.run(scp + [archive, ssh_user_host + ':' + archive_remote], check=True)
    subprocess.run(ssh + ['rm -rf %s; mkdir -p %s; tar xzf %s -C %s'
                          % (remote, remote, archive_remote, remote)], check=True)
    installer = project.get('installer') or (
        '~/v37/bin/pyinstaller' if arch == 'x86' else '/opt/py38/bin/python3 -m PyInstaller')
    command = 'cd %s && %s --noconfirm --clean %s' % (remote, installer, project['spec'])
    result = subprocess.run(ssh + [command], text=True)
    if result.returncode != 0:
        raise RuntimeError('%s 构建失败，退出码 %s' % (arch, result.returncode))
    # 远端改成 ASCII 文件名，避免 Windows scp 对中文远端的协议校验失败
    ascii_name = '.kylin-package.bin'
    subprocess.run(ssh + ['mv -f %s/dist/%s %s/dist/%s'
                          % (remote, project['binary'], remote, ascii_name)], check=True)
    return remote


def download_binary(arch, vm, remote, project, cfg, destination):
    scp = scp_base(vm, cfg)
    ssh_user_host = '%s@%s' % (cfg.get('ssh', {}).get('user', 'builder'),
                               cfg.get('ssh', {}).get('host', '127.0.0.1'))
    binary = project['binary']
    ascii_name = project.get('remote_binary') or '.kylin-package.bin'
    subprocess.run(scp + ['%s:%s/dist/%s' % (ssh_user_host, remote, ascii_name), destination],
                   check=True)
    return destination


def _write_text(path, text, mode, bom=False):
    with open(path, 'w', encoding='utf-8-sig' if bom else 'utf-8', newline='\n') as handle:
        handle.write(text)
    os.chmod(path, mode)


def make_portable(project, binary, arch, output_dir):
    label = 'x86_64' if arch == 'x86' else 'ARM64'
    slug = project.get('slug') or project.get('remote_dir') or 'app'
    folder = '%s-%s' % (slug, label.lower())
    target = os.path.join(output_dir, folder)
    if os.path.isdir(target):
        shutil.rmtree(target)
    os.makedirs(target, exist_ok=True)

    name = '%s_%s' % (project['package_name'], label)
    bin_path = os.path.join(target, name)
    shutil.copy2(binary, bin_path)
    os.chmod(bin_path, 0o755)

    icon_src = project.get('icon')
    if not icon_src or not os.path.isfile(icon_src):
        icon_src = os.path.join(os.path.dirname(binary), 'app_icon.png')
    if os.path.isfile(icon_src):
        shutil.copy2(icon_src, os.path.join(target, 'app_icon.png'))
        os.chmod(os.path.join(target, 'app_icon.png'), 0o644)
    else:
        # 无图标的项目使用 1x1 透明 PNG 占位，保证 .desktop 与校验文件完整。
        placeholder = base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
        with open(os.path.join(target, 'app_icon.png'), 'wb') as handle:
            handle.write(placeholder)
        os.chmod(os.path.join(target, 'app_icon.png'), 0o644)

    desktop = '''[Desktop Entry]
Type=Application
Name=%s
Comment=%s（便携版）
Exec=sh -c "cd \\"$(dirname \\"$1\\")\\" && exec \\"./%s\\"" sh %%k
Icon=app_icon
Terminal=false
Categories=Office;
''' % (name, project['package_name'], name)
    _write_text(os.path.join(target, name + '.desktop'), desktop, 0o644)

    install = '''#!/bin/bash
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
BIN="$DIR/%s"
chmod +x "$BIN" "$DIR/安装.sh"
ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
mkdir -p "$ICON_DIR"
cp "$DIR/app_icon.png" "$ICON_DIR/%s.png"
DESK="$HOME/桌面"
[ -d "$DESK" ] || DESK="$HOME/Desktop"
mkdir -p "$DESK"
cat > "$DESK/%s.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=%s
Comment=%s（便携版）
Exec=$BIN
Icon=$ICON_DIR/%s.png
Terminal=false
Categories=Office;
EOF
chmod +x "$DESK/%s.desktop"
gio set "$DESK/%s.desktop" metadata::trusted true 2>/dev/null || true
echo "安装完成：桌面已生成「%s」启动器。"
''' % (name, name, name, name, project['package_name'], name, name, name, name)
    _write_text(os.path.join(target, '安装.sh'), install, 0o755)

    readme = '''%s（%s）便携版

一、适用系统
- %s：麒麟 V10 桌面/服务器版
- 目标机无需安装 Python、无需联网。

二、安装
1. 整个文件夹拷到麒麟机器；
2. 双击「安装.sh」（或终端执行 bash 安装.sh）；
3. 桌面生成「%s」启动器；
4. 首次运行若被安全中心拦截，选择“始终允许”。

三、说明
- 支持导入 .et / .xls / .xlsx；带打开密码的文件会弹窗要密码；
- 密码只用于本次解密，不保存。

四、校验
sha256sum -c SHA256SUMS.txt
''' % (project['package_name'], arch, label, name)
    _write_text(os.path.join(target, '使用说明.txt'), readme, 0o644, bom=True)

    rows = []
    for item in ('app_icon.png', name + '.desktop', '安装.sh', '使用说明.txt', name):
        path = os.path.join(target, item)
        digest = hashlib.sha256(open(path, 'rb').read()).hexdigest()
        rows.append('%s  %s' % (digest, item))
    _write_text(os.path.join(target, 'SHA256SUMS.txt'), '\n'.join(rows) + '\n', 0o644)

    zip_path = os.path.join(output_dir, folder + '.zip')
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as archive:
        root_info = zipfile.ZipInfo(folder + '/')
        root_info.create_system = 3
        root_info.external_attr = ((stat.S_IFDIR | 0o755) << 16)
        archive.writestr(root_info, b'')
        for base, _dirs, files in os.walk(target):
            for item in files:
                path = os.path.join(base, item)
                rel = os.path.relpath(path, target).replace(os.sep, '/')
                mode = 0o755 if item in ('安装.sh', name) else 0o644
                info = zipfile.ZipInfo('%s/%s' % (folder, rel))
                info.create_system = 3
                info.external_attr = ((stat.S_IFREG | mode) << 16)
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, open(path, 'rb').read())
    return zip_path


def build_project(arch, project_name, cfg, skip_vm=False, keep_vm=False):
    project = cfg['projects'][project_name]
    vm = cfg['vm'][arch]
    proc = None
    log = None
    out_root = cfg.get('output_dir') or 'out'
    if not os.path.isabs(out_root):
        out_root = os.path.join(ROOT, out_root)
    os.makedirs(out_root, exist_ok=True)
    if not skip_vm:
        proc, log = start_vm(arch, vm)
    try:
        if not wait_ssh(vm, cfg):
            raise RuntimeError('%s SSH 未就绪，检查虚拟机镜像和端口' % arch)
        remote = remote_build(arch, vm, project, cfg)
        temp_dir = os.path.join(out_root, arch)
        os.makedirs(temp_dir, exist_ok=True)
        binary = download_binary(arch, vm, remote, project, cfg,
                                 os.path.join(temp_dir, project['binary']))
        os.chmod(binary, 0o755)
        zip_path = make_portable(project, binary, arch, out_root)
        print('OK %s %s: %s' % (project_name, arch, zip_path))
        return zip_path
    finally:
        if proc is not None and not keep_vm:
            proc.terminate()
            if log:
                log.close()


def main():
    parser = argparse.ArgumentParser(description='Kylin V10 portable builder')
    parser.add_argument('--config', default=os.path.join(ROOT, 'config.json'))
    parser.add_argument('--project', help='projects key in config')
    parser.add_argument('--arch', choices=['x86', 'arm', 'all'], default='all')
    parser.add_argument('--skip-vm', action='store_true', help='VMs already running')
    parser.add_argument('--keep-vm', action='store_true')
    parser.add_argument('--check', action='store_true', help='only validate config')
    args = parser.parse_args()
    cfg = load_config(args.config)
    errors = check_config(cfg)
    if args.check:
        print('\n'.join(errors) if errors else 'config OK')
        return 1 if errors else 0
    if errors:
        print('\n'.join(errors), file=sys.stderr)
        return 1
    archs = ['x86', 'arm'] if args.arch == 'all' else [args.arch]
    for arch in archs:
        build_project(arch, args.project, cfg, args.skip_vm, args.keep_vm)
    return 0


if __name__ == '__main__':
    sys.exit(main())
