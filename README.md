# Kylin V10 双架构打包工具包

在另一台 Windows 电脑上构建麒麟 V10 **x86_64 / ARM64** 单文件包。

> 重要：QEMU 虚拟机的系统镜像约 19GB，不能上传 GitHub。  
> 本仓库提供**打包脚本、配置、说明和测试**；VM 镜像由你用移动硬盘/U 盘拷贝到本工具包的 `vm/` 目录。
>
> 另一台电脑的完整步骤见：[另一台电脑打包说明](docs/另一台电脑打包说明.md)

## 目录

```
kylin-build-kit/
├── build.py                 # 构建驱动
├── config.example.json      # 配置模板
├── setup.ps1                # 环境自检
├── vm/                      # 放麒麟 VM 镜像（不入库）
├── keys/                    # 放 SSH 私钥 id_ed25519（不入库）
├── projects/                # 放待打包源码（不入库）
├── logs/                    # QEMU 日志
└── out/                     # 构建产物
```

## 第一次使用

### 1. 安装依赖

- Windows 10/11；
- Python 3.8+；
- QEMU（Windows 版，建议 7.x 以上）；
- Git for Windows（提供 `ssh`、`scp`、`tar`）。

### 2. 拷贝 VM 镜像

从原打包电脑拷贝：

| 文件 | 放到 | 大小参考 |
|---|---|---|
| `bionic-amd64.img` | `vm/bionic-amd64.img` | 7.2GB |
| `bionic-arm64.qcow2` | `vm/bionic-arm64.qcow2` | 12GB |
| `edk2-aarch64-code.fd` | `vm/edk2-aarch64-code.fd` | 64MB |
| `keys/id_ed25519` | `keys/id_ed25519` | 私钥，禁止上传 |

这两个镜像内已安装 Python 3.7/3.8、PyInstaller 和项目依赖。**换电脑只拷贝镜像，不需要重装虚拟机。**

### 3. 拷贝源码

把需要打包的源码放到 `projects/`，例如：

```
projects/asset-ledger-kylin
projects/audit-charts-kylin
projects/bank-recon-tool
```

### 4. 配置

```powershell
copy config.example.json config.json
notepad config.json
```

重点改：

- `vm.x86.qemu`、`vm.arm.qemu`：本机 QEMU 路径；
- `vm.*.image`：镜像路径；
- `ssh.key`：SSH 私钥路径；
- `projects.*.source`：源码路径。

### 5. 自检

```powershell
python build.py --check
```

应输出：

```
config OK
```

### 6. 打包

```powershell
# 只打 x86
python build.py --project asset --arch x86

# 只打 ARM
python build.py --project asset --arch arm

# 两个架构依次打
python build.py --project asset --arch all
```

产物：

```
out/固定资产台账统计_x86.zip
out/固定资产台账统计_arm.zip
```

支持项目：`asset`、`audit`、`bank`、`five`，可在 `config.json` 中继续加。

## 虚拟机已启动时

如果你已经手动启动了两个 QEMU 虚拟机：

```powershell
python build.py --project asset --arch all --skip-vm
```

## 注意

- QEMU 的 x86 镜像格式是 `qcow2`，不能写成 `raw`；
- ARM 必须加 `edk2-aarch64-code.fd`；
- SSH 端口默认 x86 `2224`、ARM `2222`；
- 构建脚本会先 `tar` 源码，排除 `.git`、`dist*`、`build`、`__pycache__`；
- 每个项目打包完会自动关闭本次启动的 QEMU；
- 镜像、私钥、源码和产物都不要提交 Git（已在 `.gitignore` 排除）。

## Debian 10 镜像适配（本机实践）

原脚本按 Ubuntu bionic 镜像编写；若改用 Debian 10 云镜像（glibc 2.28，Python 3.7），需注意：

- `config.json` 的 `vm.x86.nic` 设为 `virtio-net-pci`（Debian 云内核没有 e1000 驱动）；
- `build.py` 已支持 `nic` 字段，默认仍是 `e1000`，不影响原 bionic 镜像；
- 远端路径固定为 `/home/<ssh.user>/kylin-builds`，下载前把中文产物名改成 `.kylin-package.bin`，避免 Windows scp 对中文远端名的协议校验失败；
- `setup.ps1` 已修正 `Get-Command` 的误报（原先会把 python/ssh/scp/tar 报成 MISS）。

## 便携包规范（与既往发行一致）

`build.py` 的 `make_portable` 已统一按以下规范出包：

```
<slug>-<arch>/
├── <程序名>_<x86_64|ARM64>        # 0755
├── 安装.sh                        # 0755，生成桌面启动器
├── <程序名>_<arch>.desktop        # 0644
├── app_icon.png                   # 0644，启动器图标
├── 使用说明.txt                   # 0644
└── SHA256SUMS.txt                 # 0644
```

- 目录、二进制名带架构后缀；`slug` 在 `config.json` 的 `projects.*` 中配置；
- `安装.sh` 把图标复制到 `~/.local/share/icons/hicolor/256x256/apps/`，在 `~/桌面`（或 `~/Desktop`）写 `.desktop` 并 `gio set metadata::trusted`；
- zip 用 `create_system=3` 写入 Unix 权限，避免解压后丢执行位。

## 发行包输出目录

- `config.json` 的 `output_dir` 指定发行包输出目录，支持绝对路径或相对工具包的路径；
- 本机设置为 `D:/开发项目文件/_发行包/金融五篇大文章`，打包结果不再写入 `kylin-build-kit/out/`；
- 工具包只保留脚本、镜像、密钥和源码快照，`out/` 不再作为发行包存放地；
- `output_dir` 为空或未配置时，仍回退到工具包 `out/`（兼容旧配置）。
