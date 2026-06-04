"""示例脚本：支持接收配置文件路径参数 python 1hello.py config1.txt"""
import sys

print("Hello, World!")
if len(sys.argv) > 1:
    cfg_path = sys.argv[1]
    print(f"使用配置文件: {cfg_path}")
    try:
        with open(cfg_path, encoding="utf-8") as f:
            print(f.read())
    except OSError as e:
        print(f"读取配置失败: {e}", file=sys.stderr)
        sys.exit(1)