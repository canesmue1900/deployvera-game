# DeployVera 小游戏

贪吃蛇网页小游戏 + 容器实测配置页，纯 Python 标准库，无第三方依赖。

- `/` 游戏与配置页（容器 cgroup 实测 CPU 配额/内存上限、宿主机与网络）
- `/health` 返回 `ok`
- `/info` JSON 版配置

本地运行：`PORT=8080 python3 main.py`
Docker：`docker build -t deployvera-game . && docker run -p 8080:8080 deployvera-game`
