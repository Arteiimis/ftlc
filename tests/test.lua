--!FTLC addon for xmake
--
-- Licensed under the Apache License, Version 2.0 (the "License");
-- you may not use this file except in compliance with the License.
-- You may obtain a copy of the License at
--
--     http://www.apache.org/licenses/LICENSE-2.0
--
-- Unless required by applicable law or agreed to in writing, software
-- distributed under the License is distributed on an "AS IS" BASIS,
-- WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
-- See the License for the specific language governing permissions and
-- limitations under the License.
--
-- @file        test.lua
--

import("lib.detect.find_tool")
import("core.package.addon")

local scriptdir = path.absolute(os.scriptdir())
local addonroot = path.directory(scriptdir)
local projectdir = path.join(scriptdir, "project")

function _copy_project(workdir)
    for _, relpath in ipairs({"xmake.lua", "src/main.c", "src/util.c", "src/greeter.cpp",
                              "inc/config.h", "inc/util.h", "inc/greeter.hpp",
                              "sysinc/sysconfig.h"}) do
        local dstfile = path.join(workdir, relpath)
        os.mkdir(path.directory(dstfile))
        os.cp(path.join(projectdir, relpath), dstfile)
    end
end

function _run_xmake(workdir, argv, opt)
    opt = opt or {}
    local envs = {
        XMAKE_PROGRAM_DIR = os.programdir(),
        XMAKE_PROGRAM_FILE = os.programfile(),
        XMAKE_STATS = "false"
    }
    local globaldir = os.getenv("XMAKE_GLOBALDIR")
    if globaldir then
        envs.XMAKE_GLOBALDIR = globaldir
    end
    for k, v in pairs(opt.envs or {}) do
        envs[k] = v
    end
    opt.curdir = workdir
    opt.envs = envs
    return os.execv(os.programfile(), argv, opt)
end

function _binary_path(workdir, mode)
    local name = is_host("windows") and "demo.exe" or "demo"
    return path.join(workdir, "build", os.host(), os.arch(), mode or "release", name)
end

function _require_ftlc()
    if find_tool("ftlc") then
        return true
    end
    print("ftlc not found, skipping build tests")
    return false
end

function test_addon_install()
    local installed = addon.resolve_reference("@addon/ftlc/ftlc", "/", "toolchains")
    assert(installed and os.isfile(path.join(installed.dir, installed.name, "xmake.lua")), "ftlc toolchain was not installed")
    assert(import("detect.tools.find_ftlc", {try = true}), "find_ftlc global module was not exported")
    assert(import("core.tools.ftlc", {try = true}), "core.tools.ftlc global module was not exported")
    assert(import("core.tools.ftlc.has_flags", {try = true}), "core.tools.ftlc.has_flags global module was not exported")
    print("test_addon_install: ok")
end

function test_build()
    if not _require_ftlc() then
        return
    end
    local workdir = os.tmpfile() .. ".dir"
    try
    {
        function ()
            _copy_project(workdir)
            _run_xmake(workdir, {"f", "-y", "-m", "release"})
            _run_xmake(workdir, {"-y"})
            local output = os.iorunv(_binary_path(workdir, "release"), {}):trim()
            assert(output == "42 hello-from-header:sys-from-header greeter:hello-from-header hello-from-header", output)
        end,
        finally
        {
            function (ok, errors)
                os.tryrm(workdir)
                if not ok then
                    raise(errors)
                end
            end
        }
    }
    print("test_build: ok")
end

function test_debug_build()
    if not _require_ftlc() then
        return
    end
    local workdir = os.tmpfile() .. ".dir"
    try
    {
        function ()
            _copy_project(workdir)
            _run_xmake(workdir, {"f", "-y", "-m", "debug"})
            _run_xmake(workdir, {"-y"})
            local output = os.iorunv(_binary_path(workdir, "debug"), {}):trim()
            assert(output == "42 hello-from-header:sys-from-header greeter:hello-from-header hello-from-header", output)
        end,
        finally
        {
            function (ok, errors)
                os.tryrm(workdir)
                if not ok then
                    raise(errors)
                end
            end
        }
    }
    print("test_debug_build: ok")
end

function test_incremental_header_change()
    if not _require_ftlc() then
        return
    end
    local workdir = os.tmpfile() .. ".dir"
    try
    {
        function ()
            _copy_project(workdir)
            _run_xmake(workdir, {"f", "-y", "-m", "release"})
            _run_xmake(workdir, {"-y"})
            local output = os.iorunv(_binary_path(workdir, "release"), {}):trim()
            assert(output == "42 hello-from-header:sys-from-header greeter:hello-from-header hello-from-header", output)

            -- xmake must rebuild objects that include headers from -isystem via the -MD depfile,
            -- otherwise FTLC rejects the stale objects when linking.
            os.sleep(1100)
            io.writefile(path.join(workdir, "sysinc", "sysconfig.h"),
                "#pragma once\n#define FTLC_SYS_TAG \"sys-changed\"\n")
            _run_xmake(workdir, {"-y"})
            output = os.iorunv(_binary_path(workdir, "release"), {}):trim()
            assert(output == "42 hello-from-header:sys-changed greeter:hello-from-header hello-from-header", output)
        end,
        finally
        {
            function (ok, errors)
                os.tryrm(workdir)
                if not ok then
                    raise(errors)
                end
            end
        }
    }
    print("test_incremental_header_change: ok")
end

function test_shared_rejected()
    if not _require_ftlc() then
        return
    end
    local workdir = os.tmpfile() .. ".dir"
    try
    {
        function ()
            os.mkdir(path.join(workdir, "src"))
            io.writefile(path.join(workdir, "xmake.lua"), [[
set_toolchains("@addon/ftlc/ftlc")
target("sharedlib")
    set_kind("shared")
    add_files("src/lib.c")
]])
            io.writefile(path.join(workdir, "src", "lib.c"), "int answer(void) { return 42; }\n")
            _run_xmake(workdir, {"f", "-y", "-m", "release"})
            local stdout = path.join(workdir, "stdout.log")
            local stderr = path.join(workdir, "stderr.log")
            local status, errors = _run_xmake(workdir, {"-y"}, {
                try = true,
                timeout = 60000,
                stdout = stdout,
                stderr = stderr
            })
            local output = (io.readfile(stdout) or "") .. (io.readfile(stderr) or "")
            assert(status ~= nil and errors ~= "wait process timeout", tostring(errors) .. "\n" .. output)
            assert(status ~= 0, output)
            assert(output:find("does not support shared libraries", 1, true), output)
        end,
        finally
        {
            function (ok, errors)
                os.tryrm(workdir)
                if not ok then
                    raise(errors)
                end
            end
        }
    }
    print("test_shared_rejected: ok")
end

function main(...)
    if not table.contains({...}, "--installed") then
        local testdir = os.tmpfile() .. "-ftlc-addon"
        local envs = {XMAKE_GLOBALDIR = testdir, XMAKE_STATS = "false"}
        local errors
        try
        {
            function ()
                os.vrunv(os.programfile(), {"addon", "--install", "-y", addonroot}, {envs = envs})
                os.vrunv(os.programfile(), {"lua", "-D", path.join(scriptdir, "test.lua"), "--installed"}, {envs = envs})
            end,
            catch
            {
                function (message)
                    errors = message
                end
            }
        }
        os.tryrm(testdir)
        if errors then
            raise(errors)
        end
        return
    end
    test_addon_install()
    test_build()
    test_debug_build()
    test_incremental_header_change()
    test_shared_rejected()
    print("all tests passed")
end
