# ftlc

An Xmake addon for [FTLC](https://github.com/rysana-os/ftlc), a C23/C++23 compiler.
Requires Xmake 3.1.1 or later with addon support.

## Use the toolchain package

The addon distributes the toolchain definition. The compiler package is provided by xmake-repo:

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

Xmake installs the addon first, then downloads the FTLC binary matching the host platform.
No manual addon installation or PATH change is required.

The addon and compiler package are both named `ftlc`, but are resolved from `addons/` and
`packages/` respectively. Installing the addon alone does not download the compiler.

## Use an existing FTLC binary

```lua
add_addons("ftlc")

target("hello")
    set_kind("binary")
    set_toolchains("@addon/ftlc/ftlc")
    add_files("src/main.c")
```

Locate the compiler with `--bin=/path/to/dir`, `--sdk=/path/to/ftlc-dir`, or put its directory
on `PATH`. FTLC ships target-specific binary names such as `ftlc-x64-linux`,
`ftlc-x64-windows.exe`, `ftlc-a64-linux`, and `ftlc-a64-macos`; the addon also accepts the
generic name `ftlc`.

## Supported targets

| Platform | Architecture |
| --- | --- |
| `linux` | `x86_64`, `arm64` |
| `windows` | `x86_64` |
| `macosx` | `arm64` |

FTLC does not support shared libraries or prebuilt object/library inputs. Static archives use
a GNU-compatible `ar` / `llvm-ar` (or `ar`) and the `lib<name>.a` naming convention. Header
dependencies are tracked with `-MD` so headers included via `-isystem` are rebuilt correctly.

## Local development

Install the working copy instead of downloading the addon:

```sh
xmake addon --install .
xmake lua -vD tests/test.lua
```

Put an FTLC binary on `PATH` to run the real build tests; otherwise build tests are skipped.
The test runner installs the addon into a temporary `XMAKE_GLOBALDIR`.

## Package update automation

The `Sync xmake-repo package` workflow runs hourly, waits for the latest stable FTLC release to
remain unchanged for 6 hours, and keeps a single `auto/ftlc` pull request updated in
`xmake-io/xmake-repo`. Intermediate unmerged versions are replaced rather than opening extra PRs.

Configure the `XMAKE_REPO_TOKEN` repository secret with a classic PAT that has the `public_repo`
scope. A manual `workflow_dispatch` run with `force` bypasses the stability window and the
closed-PR guard; a sync PR closed without merging otherwise blocks automatic runs until resolved.

## License

Apache-2.0. The toolchain implementation retains its Xmake copyright and license headers.
