# 本地依赖安全补丁

`braces@3.0.3.patch` 针对 [GHSA-vfj7-8cjw-p6xm](https://github.com/advisories/GHSA-vfj7-8cjw-p6xm)（CVE-2026-93687）。截至 2026-10-19，上游尚未发布修复版，npm 最新版仍为 3.0.3。

该包由 ESLint 的 fast-glob/micromatch 和 lint-staged 间接使用。补丁为 compile、expand、stringify 三个递归遍历器增加 100 层深度上限，超过时抛出可识别的 SyntaxError，限制递归栈消耗；保留普通嵌套 glob 的结果和 CommonJS API。pnpm 通过 patchedDependencies 和锁文件哈希自动应用补丁。

回归验证：`pnpm test:unit tests/unit/security/braces.test.ts --no-cache`。测试从两个实际调用方解析包，覆盖深层括号字符串、直接传入 AST 和正常嵌套 glob；未应用补丁时安全用例失败，应用后 20 项通过。

审计按包版本判断，无法识别本地补丁，因此此公告仍会报出。pnpm-workspace.yaml 仅对这个已修补的 GHSA ID 登记审计例外，继续保留其他 high/critical 漏洞的阻断。上游发布包含深度保护的兼容补丁后，应更新锁文件并同时删除本地补丁、patchedDependencies 和对应审计例外，保留回归测试。
