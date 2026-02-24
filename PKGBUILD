# Maintainer: Hazza
pkgname=haznet
pkgver=1.0.0
pkgrel=1
pkgdesc="HazNet — Advanced Linux Network Performance Tuning Tool (GUI & TUI)"
arch=('any')
url="https://github.com/8hodgsonkh/haznet"
license=('MIT')
depends=(
    'python>=3.10'
    'python-pyqt6'
    'ethtool'
    'iproute2'
)
optdepends=(
    'polkit: graphical password prompt for privilege elevation'
    'iperf3: built-in bandwidth benchmarking'
)
makedepends=(
    'python-build'
    'python-installer'
    'python-setuptools'
    'python-wheel'
    'git'
)
source=("git+https://github.com/8hodgsonkh/haznet.git")
sha256sums=('SKIP')
backup=()

build() {
    cd "$srcdir/haznet"
    rm -rf dist/ build/ *.egg-info
    python -m build --wheel --no-isolation
}

package() {
    cd "$srcdir/haznet"

    # Install the Python package
    python -m installer --destdir="$pkgdir" dist/*.whl

    # Install launcher wrapper (handles pkexec elevation + Wayland env)
    install -Dm755 /dev/stdin "$pkgdir/usr/bin/haznet-gui" << 'EOF'
#!/bin/bash
# HazNet GUI launcher with automatic privilege elevation
# Copyright (c) 2025-2026 Hazza
# On Wayland, we must forward display environment through pkexec.

if [ "$EUID" -eq 0 ]; then
    exec python3 -c "from haznet.gui import main; main()" "$@"
else
    exec pkexec env \
        DISPLAY="${DISPLAY:-}" \
        XAUTHORITY="${XAUTHORITY:-}" \
        WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-}" \
        XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-}" \
        SUDO_USER="$(whoami)" \
        python3 -c "from haznet.gui import main; main()" "$@"
fi
EOF

    # Install .desktop entry
    install -Dm644 "$srcdir/haznet/haznet.desktop" \
        "$pkgdir/usr/share/applications/haznet.desktop"

    # Install icon
    install -Dm644 "$srcdir/haznet/haznet.svg" \
        "$pkgdir/usr/share/icons/hicolor/scalable/apps/haznet.svg"

    # Install polkit policy
    install -Dm644 "$srcdir/haznet/org.haznet.policy" \
        "$pkgdir/usr/share/polkit-1/actions/org.haznet.policy"

    # Install license
    install -Dm644 "$srcdir/haznet/LICENSE.md" \
        "$pkgdir/usr/share/licenses/$pkgname/LICENSE" 2>/dev/null || true
}
