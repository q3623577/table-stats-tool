# 表格统计工具

一个本地运行的表格统计 Web 工具，支持上传 `Excel/CSV`、按向导完成字段映射/筛选/分组/派生字段/聚合指标配置，并在导出前做规则校验和样例预演。

## 本地开发

安装依赖：

```bash
python -m pip install -e .[dev]
```

启动服务：

```bash
python -m uvicorn table_stats_tool.main:app --host 127.0.0.1 --port 8124
```

也可以直接启动安装版同款入口：

```bash
python -m table_stats_tool.desktop
```

运行测试：

```bash
python -m pytest -q
```

## Windows 安装版构建

安装打包依赖：

```bash
python -m pip install -e ".[build]"
```

准备条件：

- 已安装 `PyInstaller`
- 已安装 `Inno Setup`，并能通过 `iscc` 调用

构建安装包：

```powershell
powershell -ExecutionPolicy Bypass -File .\windows\build_installer.ps1
```

构建结果：

- 应用目录：`dist\TableStatsTool\`
- 安装包：`dist\installer\TableStatsTool-Setup.exe`

## 安装版使用说明

- 用户不需要单独安装 Python
- 安装完成后双击桌面快捷方式即可启动
- 应用会自动在本机拉起服务并打开浏览器页面
- 数据默认保存在 `%LOCALAPPDATA%\TableStatsTool\data`
- 服务日志默认写到 `%LOCALAPPDATA%\TableStatsTool\logs\server.log`

## 默认模板

- 安装版内置一份默认模板：`拼多多袜子月度统计`
- 每个用户第一次启动时，系统会自动复制一份到自己的本地模板库
- 这份模板可直接套用、修改、另存和删除
- 删除后不会在下次启动时自动恢复

## AI 配置

- `Base URL / API Key / Model` 由每个使用者自己填写
- AI 设置保存在各自本机的数据目录中

## 普通用户怎么反馈问题

如果别人用安装版时遇到问题，建议一起提供：

1. 使用的原始表格
2. 套用的模板名称
3. 页面截图
4. `%LOCALAPPDATA%\TableStatsTool\logs\server.log`

## 常见问题

- 如果双击后没有打开页面，先检查本机是否有安全软件拦截
- 如果默认端口被占用，启动器会尝试切换到其他本地端口
- 如果需要清理模板、上传数据和导出结果，可以直接删除 `%LOCALAPPDATA%\TableStatsTool\data`
