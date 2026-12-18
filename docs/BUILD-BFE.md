# 从源码构建 BFE-Patch

在 Windows x64 上使用 Git、Python 3.12 或更高版本、PowerShell 7 和含 windres、objdump 的 MinGW-w64 UCRT 工具链。将 gcc、git 和 python 加入当前终端的 PATH。构建和安装都无需访问 MSK 的账号文件。

1. 克隆仓库，检出发布标签，确认工作区干净。不要从 GitHub 自动生成的源码压缩包打正式包，构建器会校验完整的 Git 提交。
2. 下载 [Python 3.14.10 Windows x64 嵌入包](https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip)，原样解压到仓库同级的 runtime 目录。打包器会核对所有文件的组合摘要。
3. 在仓库根目录运行以下命令。使用空的输出目录，打包器会拒绝覆盖已有附件。

```powershell
git checkout v1.0.0
python -B -m unittest discover -s tests -q
python -B tools/pack_release.py --check --tag v1.0.0
$base = Split-Path -Parent (Get-Location).Path
$dll = Join-Path $base 'dinput8.dll'
$zip = Join-Path $base 'dist/BFE-Patch-v1.0.0-win-x64.zip'
./proxy/build.ps1 -Gcc (Get-Command gcc.exe).Source -Out $dll
python -B tools/pack_release.py --bfe-release --tag v1.0.0 --proxy $dll --objdump (Get-Command objdump.exe).Source --gui-runtime "$base/runtime" --out $zip
python -B tools/pack_release.py --verify $zip
python -B tools/run_pack_tests.py $zip
```

工具会核对 DLL 的版本和提交信息，生成 116 条默认规则，将成品 DLL 的 SHA-256 写入打包副本中的兼容检查模块，并对压缩包文件列表和校验值进行验证。发布包内 game-path.txt 应为空。每次编译的 DLL 字节可能不同，请保留管理原安装的独立版文件夹。

仓库中 release 目录和部分开发工具沿用上游结构，供兼容性回归测试。面向玩家的 BFE 安装包只使用上述带 --bfe-release 参数的流程。测试目录中的模拟启动不会替代游戏实测。
