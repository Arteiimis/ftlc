addon("ftlc")
    set_homepage("https://github.com/Arteiimis/ftlc")
    set_description("FTLC C23/C++23 compiler toolchain support for Xmake")
    set_license("Apache-2.0")
    set_sourcedir("src")
    add_globalmodules(
        "detect.tools.find_ftlc",
        "core.tools.ftlc",
        "core.tools.ftlc.has_flags")
