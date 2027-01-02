# ftlc

Xmake 的 [FTLC](https://github.com/rysana-os/ftlc) C23/C++23 编译器 addon，需要 Xmake 3.1.1 及以上版本。

## 使用编译器包

addon 只提供工具链定义，编译器包由 xmake-repo 提供：

```lua
add_addons("ftlc 1.0.0")
add_requires("ftlc 0.5.7", {system = false})

target("hello")
    set_kind("binary")
    set_toolchains("@addon/ftlc/ftlc", {packages = "ftlc"})
    add_files("src/main.c")
```

```sh
xmake -y
```

Xmake 会先安装 addon，再自动下载与宿主平台匹配的 FTLC 二进制，无需手动设置 PATH。

addon 和编译器包都叫 `ftlc`，但分别从 `addons/` 和 `packages/` 解析。只安装 addon 不会下载编译器。

## 使用已有 FTLC 二进制

```lua
add_addons("ftlc")

target("hello")
    set_kind("binary")
    set_toolchains("@addon/ftlc/ftlc")
    add_files("src/main.c")
```

通过 `--bin=/path/to/dir`、`--sdk=/path/to/ftlc-dir` 或 `PATH` 指定编译器位置。
FTLC 按目标提供不同二进制名（如 `ftlc-x64-linux`、`ftlc-x64-windows.exe`、`ftlc-a64-linux`、
`ftlc-a64-macos`），addon 也兼容通用名 `ftlc`。

## 支持目标

| 平台 | 架构 |
| --- | --- |
| `linux` | `x86_64`、`arm64` |
| `windows` | `x86_64` |
| `macosx` | `arm64` |

FTLC 不支持 shared 库和预编译对象/库输入。静态库使用 GNU 兼容的 `ar` / `llvm-ar`（或 `ar`）并遵循 `lib<name>.a` 命名。头文件依赖使用 `-MD` 跟踪，确保 `-isystem` 头文件变更能够触发重新编译。

## 本地开发

安装当前工作副本并运行测试：

```sh
xmake addon --install .
xmake lua -vD tests/test.lua
```

将 FTLC 二进制放入 `PATH` 后会执行真实构建测试，否则跳过构建测试。测试会在临时的 `XMAKE_GLOBALDIR` 中安装 addon。

## 包更新自动化

`Sync xmake-repo package` workflow 每小时运行一次，等待最新稳定版 FTLC 发布后 6 小时内没有新版本，
然后在 `xmake-io/xmake-repo` 中维护同一个 `auto/ftlc` PR。未合并的中间版本会被替换，避免堆积多个 PR。

在仓库中配置 `XMAKE_REPO_TOKEN` secret：使用带 `public_repo` 权限的 classic PAT。
手动触发 `workflow_dispatch` 并启用 `force` 可跳过稳定窗口和已关闭 PR 的保护；否则同步 PR 被关闭且未合并时，
自动同步会暂停，直到手动处理。

## 许可证

Apache-2.0，工具链实现保留 Xmake 的版权和许可证声明。
