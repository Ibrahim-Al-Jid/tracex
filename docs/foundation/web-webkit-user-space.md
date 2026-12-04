# Running Playwright WebKit without root

The bundled WebKit (Playwright build 2388, WebKit 27.2, Linux) does not start on a machine that lacks some system libraries and where nothing can be installed with root. This is how it was started anyway on Ubuntu 22.04. It is Playwright's WebKit port, not Safari.

1. List the missing libraries: `ldd ~/.cache/ms-playwright/webkit-*/minibrowser-wpe/bin/MiniBrowser | grep "not found"`. Playwright's own `playwright install-deps` list for the distribution names the packages (libsoup-3.0-0, libgtk-4-1, libevent-2.1-7, libavif13, libffi7, the GStreamer plugin packages).
2. Download those `.deb` files and their missing dependencies from the Ubuntu archive without installing them, and unpack each with `dpkg-deb -x file.deb ~/wkdeps/root`.
3. `libbacktrace` and `libjxl` ship inside the browser download (`sys/lib`), so they need nothing.
4. The `MiniBrowser` wrapper script in `minibrowser-wpe` and `minibrowser-gtk` sets `LD_LIBRARY_PATH` itself. Append `:${TRACEX_EXTRA_LIBS}` to that line.
5. Run with `PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS=1` and `TRACEX_EXTRA_LIBS=$HOME/wkdeps/root/usr/lib/x86_64-linux-gnu:$HOME/wkdeps/root/lib/x86_64-linux-gnu`, then `TRACEX_BROWSERS=webkit npx playwright test`.

The edit in step 4 lives in the Playwright cache, not in the repository. On a machine where `npx playwright install-deps webkit` works, none of this is needed.
