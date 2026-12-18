# 变更记录（CHANGELOG）

> 补丁条数以 bf1bot_patches.txt 中实际条目为准；分组统计见文件内注释。

## [Unreleased]

## [1.0.0] · BFE-Patch 首次公开发行

- BFE-Patch 新增独立版打包和一键安装、还原。校验并备份纯 MSK 原件，支持中断恢复和重复执行，卸载时归档补丁参数和日志，保留游戏进度。

- BFE-Patch 原生模块分离步兵寻路预算、补给和驻防决策，检查 MSK v0.3 参考文件特征，拦截过期补给任务和重复防守记录。增加本地 DLL 识别和独立原生测试。

- BFE-Patch 新增可选的本地兼容模式，核验 Steam 游戏和 MSK 文件，区分启动阶段，预览并校验三个补丁文本的部署与回滚。保留上游发行入口。

[上游变更记录](https://github.com/moom1zzziii-glitch/bf1_bot-Optimize/blob/2fe6b0d3d265ad6253196f7e90044d5497368cc3/docs/CHANGELOG.md)
