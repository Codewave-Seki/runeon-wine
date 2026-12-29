# Building and Source Bundles

## 1. Fetch the pinned baseline

```bash
source_root="$(scripts/fetch-source.sh)"
```

The script uses the base the selected patch set names in its `baseId` (`base/<baseId>.json`), accepts only the archive SHA-256 pinned there and verifies `VERSION`. The default cache is under `.work/` and is not committed to Git.

- A base without `sourceUrl` has no public download: place its `sourceArchiveName` in `.work/downloads/` (or the `--work-root` given) yourself. The script still accepts it only at the pinned SHA-256.
- A component pinned to a Git commit (`sourceRepository`, `sourceCommit`) is packed from that commit and its recursive submodules, without the listed `omittedSubmodules`, with fixed timestamps, owners and order and without extended attributes. The result must match the recorded SHA-256, which was produced with the macOS bsdtar and gzip.

## 2. Apply the patch series

```bash
scripts/apply-series.sh "$source_root"
scripts/verify-source.sh "$source_root"
```

Patches must be applied in the order of the selected patch set's `series`. Already-applied patches, partial application, SHA drift, and baseline mismatches must fail rather than being skipped silently.

## 3. Runeon macOS WoW64 configuration boundary

The product build uses the complete CrossOver 26.3/Wine 11.0 source tree. Replacing individual DLLs inside an already-built `lib/wine` is not supported. The core configuration is:

```bash
"$source_root/configure" \
  --build=x86_64-apple-darwin \
  --host=x86_64-apple-darwin \
  --prefix="$install_root" \
  --enable-archs=i386,x86_64 \
  --disable-tests \
  --with-gstreamer \
  --without-usb \
  --without-pcap \
  --without-cups \
  --without-krb5 \
  --without-gssapi \
  --without-opencl \
  --without-x
```

SDL2 support is enabled: `configure` needs the SDL2 headers and records the `libSDL2-2.0.0.dylib` soname, which `winebus.sys` loads at run time to expose game controllers. Wine 11 supports only the SDL2 API, not SDL3.

Dependency preparation, GStreamer, MoltenVK, SDL2, GnuTLS, the Rockstar-scoped D2D wrapper, Apple user-local overlays, signing, and runtime component packaging remain in the Runeon product repository.

## 3a. Components built from other upstream sources

A patch set may list `components` in its manifest: modules built from another pinned upstream source instead of from the patched base. `cx26.3-wine11.0-runeon.51` has one, the ICU modules of Wine 12.0-rc2 ([review](docs/upstream-reviews.md#icu-component)):

```bash
scripts/build-icu-component.sh --work-root "$PWD/.work" "$output_dir"
```

- The script downloads `wine-12.0-rc2.tar.xz` from WineHQ and accepts only the SHA-256 in `base/wine-12.0-rc2-icu.json`. The archive is not modified.
- It needs `make`, `bison`, `flex` and MinGW-w64 with `g++` for i686 and x86_64. It builds only `dlls/icu`, `dlls/icuuc` and `dlls/icuin` and the Wine tools they need.
- `$output_dir` must not exist or be empty. It receives `lib/wine/{i386,x86_64}-windows/{icu,icuuc,icuin}.dll`, `share/wine/nls/icudtl.dat`, the licence texts under `share/wine/licenses/wine-12.0-rc2-icu/` and `SHA256SUMS`. Add these files to the installed Wine tree of the patched base; they replace nothing, as the base has no ICU modules.
- The build tree and the extracted source are removed afterwards; the verified archive stays in `.work/downloads`.

## 3b. Native arm64 build on the CrossOver Preview base

`cx27p-*` patch sets apply to the Wine tree of CrossOver Preview 20261211 (`base/crossover-preview-20261211-wine-11.23.json`, Wine 11.23). They are never selected by default: set `RUNEON_WINE_PATCHSET_DEFINITION=patchsets/<id>` for every script. The build is native on Apple silicon: the arm64 Unix side plus the arm64ec, aarch64 and i386 PE targets. The base carries no x86 emulator; FEX is built from the fork pinned in `base/metalsharp-fex-469b43766c02.json`:

```bash
bash -c 'source scripts/common.sh; fetch_component_archive base/metalsharp-fex-469b43766c02.json "$PWD/.work"'
```

A complete build of `cx27p-wine11.23-runeon.0` was verified on macOS 27.0.1 with Xcode 27.2 (Apple clang 21) for the Unix side and llvm-mingw 20261020 (clang 23.1.4) first in `PATH` for the PE targets:

```bash
"$source_root/configure" \
  --build=aarch64-apple-darwin \
  --host=aarch64-apple-darwin \
  --prefix="$install_root" \
  --enable-archs=arm64ec,aarch64,i386 \
  --disable-tests \
  --with-gstreamer \
  --without-ffmpeg \
  --without-usb \
  --without-pcap \
  --without-cups \
  --without-krb5 \
  --without-gssapi \
  --without-opencl \
  --without-x
```

- `make install` puts the loader in `lib/wine/aarch64-unix/wine.app` and signs it ad hoc with `loader/wine_arm64_entitlements.plist`. configure warns that Wine "will crash on launch" without a provisioning profile: the loader reserves the low 8 GB with its PAGEZERO, and Wine re-executes it with `posix_spawnattr_set_4k_page_size_np` to run Windows code with 4 KB host pages. An ad hoc signed loader stops at once with `failed to map the shared user data: c0000017`, for 64-bit programs too. Re-sign the installed tree with a Developer ID and a provisioning profile that grants `com.apple.developer.cross-architecture-support` before running anything but `wine --version`. Signed that way, `wineboot -i` completes in a fresh prefix, ARM64, x64 (FEX) and i386 (FEX) programs run, and `WINEDEBUG=+virtual` reports `host page size: 4k` for them.
- Patch `0311` gives the loader bundle the identifier `app.runeon.macos.wine` and the name Runeon, in the embedded `__TEXT,__info_plist` section and in `wine.app/Contents/Info.plist`, both from `loader/wine_app_info.plist.in`, and removes the loader's in-place rename of the bundle name. A provisioning profile for the runtime must be issued for that identifier.
- Patch `0310` points the arm64 `Wow64\amd64` and `Wow64\x86` values of `wine.inf` at the FEX modules; the base names `xtajit64.dll`, which has no x64 emulation, and `xtajit.dll`, which Wine does not build.
- Patch `0312` exports `__wine_virtual_enable_map_jit()` from the Unix `ntdll`. FEX's Unix library calls it at start-up (unless `METALSHARP_NO_MAPJIT=1`), after which FEX marks the allocations of its code buffers with the Wine-private attribute bit `0x80000000` (`patches/fex/0001`), Wine maps only those with MAP_JIT, and FEX switches its threads between writing and executing them with `pthread_jit_write_protect_np()`; without the call, Wine's W^X fault workaround handles them as on the base. This needs `com.apple.security.cs.allow-jit` in the loader's signature. `WINEDEBUG=+virtual` shows `MAP_JIT enabled` and the `MAP_JIT view` ranges; a write or execute fault on such memory is logged as `MAP_JIT code page … outside a JIT write window` and raised as an access violation, and a guard or decommitted page there cannot be reopened.
- Apply the patches listed under `patches` in the FEX definition to the unpacked source with `patch -p1 --fuzz=0`, after checking each SHA-256. The definition is shared by all `cx27p-*` patch sets and has the list of the newest one; `cx27p-wine11.23-runeon.0` was built without `0006`, as in the definition at its tag.
- FEX is built once per target with CMake, Ninja and its `Data/CMake/toolchain_mingw.cmake`: `MINGW_TRIPLE=arm64ec-w64-mingw32` gives `libarm64ecfex.dll`, `MINGW_TRIPLE=aarch64-w64-mingw32` gives `libwow64fex.dll`. Use `-DENABLE_LTO=OFF -DBUILD_TESTING=OFF -DTUNE_CPU=none -DTUNE_ARCH=generic`; with thin LTO the ARM64EC link fails with `undefined symbol: #SyncThreadContext (EC symbol)`.
- FEX's Unix library, `Source/Windows/UnixLib/FEXUnixLib.cpp`, is built with the host `clang++ -std=c++20 -dynamiclib` and installed as `lib/wine/aarch64-unix/libarm64ecfex.so` and `libwow64fex.so`. The two DLLs go to `lib/wine/aarch64-windows`.
- FEX calls `thread_set_x86_64_compat()` for every thread that runs x86 code, which needs `com.apple.developer.cross-architecture-support`, as starting Wine does. A call that fails is reported on stderr with its result (`patches/fex/0005`). `FEX_SILENTLOG=0` shows `Hardware TSO enabled!` when the first of the two attempts at process start succeeds; a process whose second attempt succeeds uses hardware too, without that line. `FEX_DISABLE_HW_TSO=1` selects FEX's software emulation and `FEX_TSOENABLED=0` turns the ordering off; both are for comparison.
- The Unix side, FEX's Unix library and the native dependencies are built with `MACOSX_DEPLOYMENT_TARGET=27.0`; the pinned FEX fork requires macOS 27. The prebuilt MoltenVK keeps its own minimum (11.0).
- `--without-ffmpeg` only turns off the Unix FFmpeg path; Wine's bundled PE FFmpeg under `libs/ffmpeg` is still built, as in WineHQ 11.23.
- The base's `wine.inf` installs no font files, so no stand-in fonts are needed.
- Apple components (D3DMetal, CrossArchitecture and their libraries) are never part of the build or its output.
- Patch `0101` is compiled out unless the build defines `RUNEON_MANAGED_LAUNCH_VALIDATION`: add `-DRUNEON_MANAGED_LAUNCH_VALIDATION=1` to `CPPFLAGS` when running configure for a managed build, on arm64 and x86_64 alike. The string `RUNEON_LAUNCH_GATE_GRANT` is in `bin/wineserver` of a managed build and must not be in any other.
- Patch `0342` adds the module `runeondxgi.dll`. It is built and installed like the other modules, for arm64 as ARM64X, but no program loads it unless a launcher puts it in front of another DXGI provider.
- Patch `0225` adds the module `webauthn.dll` for every PE architecture and changes `configure`; run configure again in a build tree made before it.
- Both `kernelbase.dll` files, for i386 and for the 64-bit architecture, contain the UTF-16 strings `RUNEON_LAUNCH_PREPARE_V1`, `RUNEON_LAUNCH_PREPARE_CANCEL_V1`, `RUNEON_LAUNCH_TARGET_V1`, `RUNEON_D3D12ON7_GUARD_V1` and `RUNEON_NWJS_AUTO_V1` (`0352`) and the ASCII string `runeon-app-policy-paths-1` (`0351`); `win32u.so` contains `RUNEON_FOREIGN_WINDOW_SURFACE` (`0357`). A launcher looks for them before it uses the features.
- `ntdll.so` contains the ASCII strings `runeon-dual-stack-ipv4-options-1` (`0386`) and `runeon-app-policy-paths-1` (`0340`); both `winegstreamer.dll` files contain `runeon-media-source-2d-buffers-1` and `runeon-app-policy-paths-1` (`0387`).
- From `cx27p-wine11.23-runeon.1` on, both `mscoree.dll` files contain `runeon-mono-program-subfolders-1` and `runeon-app-policy-paths-1` (`0494`), and look for Wine Mono 11.3.99 in the shared Mono directories (`0495`).
- `winemac.so` links the GameController framework (`0381`), which the macOS SDK provides.
- `0377` changes how ntdll and wineserver share msync objects, and `0380` adds an entry to the audio drivers' unix call table: take `ntdll.so` and `wineserver`, and mmdevapi and the audio drivers, from one build.

- The x86_64 `ntdll.so` contains the strings `RUNEON_ROSETTA_DEBUG_REGISTER_REPORT_V1`, `RUNEON_ROSETTA_DEBUG_REGISTERS_UNSUPPORTED`, `RUNEON_ROSETTA_CPUID7`, `RUNEON_METAL_SHADER_CACHE` and `RUNEON_METAL_SHADER_CACHE_PATH`; the arm64 one contains none of them.

## 3c. x86_64 build on the CrossOver Preview base

The same `cx27p-*` patch set and patched source also build for x86_64 (Intel, and Apple silicon under Rosetta). A complete build of `cx27p-wine11.23-runeon.0` was verified on an Apple silicon host with macOS 27.0.1 and Xcode 27.2, cross-compiling the Unix side with `CC="clang -arch x86_64"` and `CXX="clang++ -arch x86_64"` (the build tools run under Rosetta), the PE side with MinGW-w64 GCC 15.2.0 (`x86_64-w64-mingw32-gcc`, `i686-w64-mingw32-gcc`), the compiler of the `cx26.3-*` builds, and `MACOSX_DEPLOYMENT_TARGET=26.0`:

```bash
"$source_root/configure" \
  --build=x86_64-apple-darwin \
  --host=x86_64-apple-darwin \
  --prefix="$install_root" \
  --enable-archs=i386,x86_64 \
  --disable-tests \
  --with-gstreamer \
  --without-ffmpeg \
  --without-usb \
  --without-pcap \
  --without-cups \
  --without-krb5 \
  --without-gssapi \
  --without-opencl \
  --without-x
```

- The loader is the plain `lib/wine/x86_64-unix/wine`; the base builds `wine.app` only for arm64. It needs no provisioning profile.
- No FEX: the emulator patches take no effect on x86_64. `0310` edits only the `[CurrentVersionWow64.ntarm64]` section of `wine.inf`, and the cooperative suspend `0315` rechecks is requested only by arm64 threads. `0316`, `0317`, `0318`, `0320`, `0321`, `0323` and `0324` are compiled only for `__aarch64__` or `__arm64ec__`.
- `0312` defines its unix call and the MAP_JIT mapping only for arm64 macOS. A few of its changes to `dlls/ntdll/unix/virtual.c` are compiled everywhere; there `VPROT_MAPJIT` is 0 on other hosts, so they reduce to the base's logic.
- `0403`'s store helper is compiled everywhere and orders the same on x86_64; its fault branch is arm64 only. `0322`'s wow64 part is compiled everywhere too; without an emulator it only looks up the target's notification list after a cross-process write. `0325` changes a conversion between ARM64 contexts, which x86_64 does not reach.
- `0326` and `0327` are WineHQ fixes that take effect on x86_64 as well.
- `0328`'s wow64 part is compiled everywhere and stores the same results on x86_64; its ntdll part is ARM64EC only.
- `0329` takes effect only on x86_64, under Rosetta. It edits code of `0321`; on arm64 that code behaves as before and does not use the query access the server now passes to it.
- `0332`, `0330` and `0331`, in the order of the series, are compiled everywhere and take effect on x86_64
  as on arm64. `0330` and `0331` need `0332`.
- `0101`, `0162` and `0340` to `0349` have no architecture-specific code and behave the same on x86_64 as on arm64.
- `0103`, `0125`, `0136`, `0183`, `0225` and `0350` to `0358` have none either. `0354` registers the x64 app package on arm64 too.
- `0122`, `0128`, `0161`, `0203`, `0222`, `0230`, `0231`, `0370` to `0372` and `0374` to `0388` have none either. `0373` is for the i386 code of this build: GCC uses the x87 unit there without it, and the clang of the arm64 build does not.
- `0400`, `0402`, `0407` and `0413` take effect only on x86_64, under Rosetta, and only with their policy values or variable. `0404` and `0410` are x86_64 only as well; `0410` changes the inline `SetLastError()` in `include/winbase.h`, so build every x86_64 PE module again after applying it. `0491` is the arm64 part of `0407`.
- `0401`, `0406` and `0409` have code for both hosts. `0124`, `0131`, `0213`, `0405`, `0408`, `0411` and `0412` have no architecture-specific code.
- `0420` changes only the ARM64EC objects of `libs/ffmpeg`, and `0428` the x86_64, ARM64 and ARM64EC code of the C runtimes. `0421` to `0427` and `0429` to `0434` have no architecture-specific code.
- `0440` is for macOS on both hosts. `0441` to `0449`, `0479` and `0481` to `0485` have no architecture-specific code. `0480` changes the arm64 build only. `0486` is compiled into every i386 `ntdll` and takes effect only on arm64.
- `0311` names the loader Runeon here too, but the x86_64 loader keeps the identifier `com.codeweavers.CrossOver.wineloader`, after which Metal names its shader cache, as in the `cx26.3-*` builds (`0177`). Only the arm64 bundle carries `app.runeon.macos.wine`.

## 4. Build the corresponding-source bundle

```bash
scripts/build-source-bundle.sh "$source_root" dist
```

The output contains the patched Wine source, base and patch manifests, patch files, `series`, maintenance scripts, the license, and build instructions. For a patch set with components it also contains each component's unmodified upstream archive under `components/`, listed in `SOURCE-MANIFEST.json`; the script downloads and verifies it if it is not in `.work/downloads`. For a Release, record the generated SHA-256 values, upload both bundles and their `.sha256` files to the public GitHub Release for the same tag, and place the immutable asset URLs in Runeon runtime component metadata and the public source offer.

## 5. Build the patch-set bundle used by the product

```bash
scripts/build-patchset-bundle.sh dist
```

The Runeon product repository downloads and verifies this smaller bundle, then applies `series` to the CrossOver archive at the pinned SHA. The patch-set bundle and complete corresponding-source bundle must come from the same tag and must not be rebuilt independently and mixed.

Candidate tags must be published as GitHub Pre-releases. The same immutable tag may become a stable Release only after the maintainer has validated the matching runtime and shipped it to users. Shipped builds must not use branch archives or `latest` URLs.

If a patch-set ID already has a tag with the same name, bundle scripts permit rebuilding only from the exact commit checked out at that tag. This prevents later documentation or script changes on `main` from silently changing historical assets. Create a new patch-set ID for continued development; do not move an old tag or replace an old Release asset.

## 6. Reproduce the targeted checks

The [tests](tests) directory is included in both patch-set and corresponding-source bundles. Use a source tree with the intended patch set already applied as `source_root`. The product configuration above disables upstream Wine tests; affected upstream suites require a separate test-enabled build. Keep the compiler and dependency `PATH` consistent between `configure` and `make`.

`scripts/integration-check.sh` runs the checks that go with the selected patch set, and CI runs it for the newest CrossOver 26.3 patch set only; for a `cx27p-*` patch set run it locally, where it also fails when a required check did not run. The commands in this section are not part of it: they belong to the first backports, are run by hand, and nothing runs them automatically.

`lifetime-check.py` applies to CrossOver 26.3 sources only; in CrossOver 27 a helper it replaces returns another type. It uses Python's standard library and `clang` on macOS. It extracts the real Direct2D/EVR functions, compiles them with small failure-injection dependencies, and checks 51 ownership assertions. Its temporary C source and executable are cleaned automatically. It does not start Wine or use a GPU.

`stream-read-check.py` similarly extracts the real WIC `stream_read` function and runs nine scenarios with 38 assertions. It covers NULL/non-NULL count pointers, full reads, successful short reads normalized to `S_FALSE`, existing `S_FALSE`, and unchanged `E_FAIL` without reading an unwritten count. A protected output slot checks the failure path. It uses dependency stubs, not Wine or real codecs, and automatically cleans its temporary build files.

The remaining commands compile the three independent Windows API probes with MinGW; they do not execute them.

```bash
python3 tests/lifetime-check.py "$source_root"
python3 tests/stream-read-check.py "$source_root"

probe_dir="$(mktemp -d)"
x86_64-w64-mingw32-gcc -std=c11 -Wall -Wextra -Werror \
  -Wno-unused-parameter -O0 tests/graphics-probe.c \
  -o "$probe_dir/graphics-probe.exe" \
  -lsecur32 -ld3d10 -ldwrite -lwindowscodecs -lole32 -luuid
x86_64-w64-mingw32-gcc -std=c11 -Wall -Wextra -Werror \
  -O2 tests/dinput-probe.c -o "$probe_dir/dinput-probe.exe" \
  -ldinput8 -ldxguid -lole32
x86_64-w64-mingw32-gcc -std=c11 -Wall -Wextra -Werror \
  -O0 -municode tests/winhttp-probe.c \
  -o "$probe_dir/winhttp-probe.exe" -lwinhttp
```

The graphics probe covers state-block masks, adapter reference ownership, SChannel contexts, WIC streams and TTC fragments. The DirectInput probe checks both action orders for identical control IDs on different device GUIDs. The WinHTTP probe uses [winhttp-fixture.py](tests/winhttp-fixture.py), which serves the long-header response and a `DIRECT` PAC only on `127.0.0.1`; it makes no external requests.

After compiling the probes, start the fixture in the same shell so `probe_dir` remains available:

```bash
fixture_port=8765
python3 tests/winhttp-fixture.py --port "$fixture_port" \
  >"$probe_dir/winhttp-fixture.log" 2>&1 &
fixture_pid=$!
cat "$probe_dir/winhttp-fixture.log"
```

Wait until the log prints `Wine regression fixture on 127.0.0.1:8765` before running a probe; read the log again if startup is still in progress. If the port is occupied, select another port and use it consistently. Through the managed launch path described below, run `winhttp-probe.exe` with arguments `headers 8765`, then `pac 8765` (substitute the selected port). The first reads the complete oversized-header response; the second checks normal and excessive PAC hostnames. These instructions do not mark API execution as passed.

After both probes finish, stop only the fixture process started above. `wait` may report termination by the requested signal:

```bash
kill -TERM "$fixture_pid"
wait "$fixture_pid" 2>/dev/null || true
```

Execute the PE probes through the Runeon product's supported managed launch path, with a genuine gatekeeper grant and isolated test prefix. An ordinary direct Wine invocation can be rejected by managed launch validation; that is not evidence that a DLL test failed. This public repository does not contain the private App test launcher or bypass the gate. Use matching builtin Wine DLLs, record the exact runtime and prefix, compare old and candidate builds, and remove temporary probe binaries after retaining lightweight results.

Probe compilation, function-level fault injection, Windows API execution, affected-module tests, and product graphics/Steam smoke are separate checks. Their current status is recorded in [the targeted review](docs/upstream-reviews.md#backports-11.16-11.17); none alone authorizes a runtime release.
