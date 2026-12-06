"""业务服务层：媒体文件落盘与作业/投喂事务编排。

为避免包初始化顺序造成循环导入，本文件不做子模块再导出，
调用方直接 `from app.services import media_service` / `homework_service`。
"""
