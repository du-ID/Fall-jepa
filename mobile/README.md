# Fall-JEPA 手机端交接说明

此包包含 2026-11-26 工作区中的安卓源码、模拟服务和团队接口资料。安卓源码包含大字深蓝界面、客厅与卧室演示视频、告警详情、处置和录像回放。

## 目录

| 目录 | 内容 |
| --- | --- |
| `android/` | Android Studio 工程、Gradle Wrapper、单元测试和内置视频 |
| `mockcloud/` | 本地模拟服务、演示页面和测试素材 |
| `docs/To_Mobile(1).md` | 移动端云端接口说明，第 9 节是版本检查和安装上报 |
| `docs/To_PC.md` | PC 控制台云端接口，含 App 版本登记、发布和提醒 |
| `docs/integration-v1.0/` | 团队联调包解包内容，包括联调步骤、OpenAPI、AsyncAPI、JSON Schema 和消息样例 |

## 编译手机体验版

1. 安装 JDK 21 和 Android SDK Platform 34。在 Android Studio 中打开 `android/`，配置本机 Android SDK。Windows 上可解压到较短的英文路径，例如 `C:\projects\Fall-JEPA-Mobile`。
2. 在 `android/` 中运行 `.\gradlew.bat -PfjOfflineDemo=true assembleDebug`。APK 生成在 `app/build/outputs/apk/debug/app-debug.apk`。
3. 手机上安装后打开「Fall-JEPA 体验版」，点「填入演示账号」后登录。体验版使用本机演示数据，可离线试用。

在 `mockcloud/` 中运行 `npm ci` 和 `npm start` 可以启动本地模拟服务，默认 HTTP 端口为 8080。[安卓开发说明](android/README.md)记录了模拟服务的地址配置方式，[交接文档](android/交接文档.md)和[演示脚本](android/演示脚本.md)记录了已有的操作流程。

## 联调现状

当前代码可运行离线体验或连接本地模拟服务。项目确认的目标是由 PC 与手机交换监护、告警和录像数据，云端提供手机 App 更新。PC 直连与云端更新仍待接入。

云端接口文档描述同一台云端服务接入 PC 和手机的流程。压缩包中的 OpenAPI 为草案，实时消息、直播和回放路径与两份 Markdown 有差异。开始联调时，以团队确认的测试环境接口版本为准。
