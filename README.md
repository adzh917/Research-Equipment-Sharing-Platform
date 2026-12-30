
# 科研设备共享平台

《软件设计与编程实践》参考题目 2 的软件工程目录。平台由浏览器界面、Python HTTP 服务和 MySQL 8.0 数据库组成。设备、账号、预约、审核、评价、公告与建议均保存在 MySQL。

## 在 Windows 本机运行

需要 Python 3.10 或以上、MySQL 8.0 和现代浏览器。确保 MySQL 的 `bin` 目录在 PATH 中，或把 `RESEARCH_MYSQLD` 设为本机的 `mysqld.exe` 路径。在本目录打开 PowerShell 执行：

    python -m pip install -r requirements.txt
    python demo.py

打开 http://127.0.0.1:8000 。关闭终端前按 Ctrl+C 停止演示服务及其 MySQL 实例。若端口 8000 已被占用，可用 `python demo.py --port 8080`。

演示模式在项目的 `.runtime` 中创建独立的 MySQL 数据目录，后续启动会保留数据。MySQL 只监听本机并使用单独的端口，电脑上已有的 MySQL 服务和数据库无需更改。

| 角色 | 账号 | 密码 |
| --- | --- | --- |
| 普通用户 | researcher | Demo2026! |
| 管理单位 · 北辰大学 | lab | Demo2026! |
| 管理单位 · 海河科研院 | lab2 | Demo2026! |
| 管理单位 · 启明研究所 | lab3 | Demo2026! |
| 主管部门 | admin | Demo2026! |

在「登录平台」窗口选择普通用户、主管部门或具体管理单位，可直接登录对应演示账号。页面图片用于界面示意，演示设备、单位和公告为样例数据。

## 连接已有 MySQL 服务

在 MySQL 中创建项目库 `research_share`，字符集使用 `utf8mb4`，为该库创建应用账号并授予库内权限。下面以运行在本机的 MySQL 为例，创建账号时请把 SQL 中的示例密码换成实际值。

```sql
CREATE DATABASE research_share CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER 'research_app'@'127.0.0.1' IDENTIFIED BY '替换成你的数据库密码';
GRANT ALL ON research_share.* TO 'research_app'@'127.0.0.1';
```

在本项目目录的 PowerShell 中设置环境变量，首次运行用 `--init` 创建表与初始主管部门账号 `admin`。默认数据库主机、端口、用户名和库名分别是 `127.0.0.1`、`3306`、`research_app`、`research_share`，可分别用 `RESEARCH_DB_HOST`、`RESEARCH_DB_PORT`、`RESEARCH_DB_USER` 和 `RESEARCH_DB_NAME` 覆盖。

```powershell
$env:RESEARCH_DB_PASSWORD = '填写应用账号的数据库密码'
$env:RESEARCH_ADMIN_PASSWORD = '设置主管部门初始密码，至少8个字符'
python app.py --init
```

后续启动执行 `python app.py`。使用此方式启动的空库，先由主管部门在「单位管理」中增设单位并在「用户管理」创建管理单位账号，再由管理单位添加实验室、填报设备。普通用户可自行注册。

从旧版本升级时，先停止应用，再重新运行 `python demo.py`。通过已有 MySQL 服务运行时，使用 `python app.py --init` 补建维护表，原有业务数据会保留。

## 操作路径

- 普通用户在「仪器大厅」按分类、关键词或高级条件检索设备。在详情中查看位置、服务要求和开放时段，选取可用时间提交预约，在「我的预约」查看审核进度和评价已完成的服务。
- 管理单位在工作台管理本单位实验室、填报和更新仪器信息，处理预约并在服务结束后确认完成。拒绝预约须填写理由。设备更新待审核时，公众继续看到之前发布的版本。
- 主管部门在工作台审核设备、管理普通用户和管理单位账号、查看分布和预约统计、发布国家平台动态。下级用户可在「建议反馈」提交建议。国家平台建议可导出，经实际渠道送达后登记转报信息。

管理单位可在「停用维护」安排或解除维护。系统会列出受影响的已确认预约，经管理单位确认后取消并向申请人显示原因。开始时间已到且尚未审核的订单显示为「已过期」。

「设备利用率」默认统计最近 30 个自然日，可按日期、单位和设备类别筛选。使用时长按已确认完成的预约区间统计，开放时长按当时已发布的开放安排计算，扣除维护时段。今天统计至当前时间。

## AI 助手

登录后打开导航栏的「AI 助手」。普通用户可按实验需求找设备、查可预约时段并生成预约草稿。管理单位可生成本单位的设备维护草稿。助手也可解释平台操作和打开预约列表。确认草稿后，预约和维护仍使用平台原有接口校验，涉及取消其他预约时会再显示受影响订单。

后端支持 OpenAI 兼容的 Responses API。使用环境变量 `RESEARCH_AI_BASE_URL`、`RESEARCH_AI_MODEL` 和 `RESEARCH_AI_API_KEY` 配置，或在已被 Git 忽略的 `.runtime/assistant.json` 中设置 `base_url`、`model` 和 `api_key`。AI 请求会向配置的服务发送用户输入、角色及匹配所需的公开目录摘要，请勿在助手中输入未公开数据。

## 运行集成验证

在一个终端启动单独的验收数据目录，再从另一个终端运行测试。测试会创建验收设备、账号、订单和建议，并在验收数据库中调整一笔订单的时间，以验证服务完成与评价操作。

```powershell
python demo.py --no-browser --port 8001 --data-dir .runtime/qa-db
python tests/test_platform.py --url http://127.0.0.1:8001 --data-dir .runtime/qa-db
```
