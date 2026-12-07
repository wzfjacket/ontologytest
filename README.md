# 葡萄酒本体与智能体实验

用于学习和验证“OWL 本体 → 本体服务 → 智能体 → MySQL 数据查询”的本地实验项目。数据库中的业务数据为模拟数据。

## 项目内容

| 路径 | 内容 |
| --- | --- |
| `WineLearning.owl` | 可在 Protégé 中打开的葡萄酒学习本体 |
| `WineLearning_学习指南.html` | 本体学习指南 |
| `winetestdb/` | MySQL 建表、模拟数据、视图、示例查询、CSV 数据及映射说明 |
| `wine-agent/` | 智能体服务、网页界面、MCP 接口及模型配置代码 |
| `wine-agent/reasoner/` | 基于 OWLAPI 与 HermiT 的 Java 本体推理桥接程序 |

## 阅读和使用

1. 在 Protégé 中打开 `WineLearning.owl`，结合学习指南查看概念、属性和关系。
2. 阅读 `winetestdb/数据库说明.html`，了解数据表和本体映射；数据库导入文件为 `winetestdb/winetestdb_full.sql`。
3. 阅读 `wine-agent/使用说明.txt` 和 `wine-agent/reasoner/README.md`，了解服务、模型配置及推理接口。

这是现有本地实验项目的源码快照。启动和构建脚本包含原开发机器的路径；在其他机器使用前，需要调整路径并准备 Python、MySQL、JDK 及 Java 依赖。Python 依赖版本见 `wine-agent/requirements.lock.txt`。

本机虚拟环境、数据库密码、模型 API Key、加密凭据文件、运行日志、Java 依赖 JAR 和编译产物不纳入版本控制。克隆仓库后需要自行安装依赖并配置凭据。
