add_addons("ftlc 1.0.0")
add_requires("ftlc 0.5.7", {system = false})

target("hello")
    set_kind("binary")
    set_toolchains("@addon/ftlc/ftlc", {packages = "ftlc"})
    add_files("src/main.c")
