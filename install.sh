#!/bin/bash
# HazNet Installer
# Copyright (c) 2025-2026 Hazza
#
# For Arch/CachyOS: use 'makepkg -si' with the PKGBUILD instead.
# This script is for distros without pacman (Debian, Fedora, etc.)
#
# What it does:
#   1. Checks/installs system dependencies
#   2. Installs the Python package system-wide
#   3. Installs .desktop entry, icon, polkit policy, launcher
#
# Usage:
#   sudo ./install.sh          # install
#   sudo ./install.sh --remove # uninstall

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

info()  { echo -e "${GREEN}[+]${NC} $*"; }
warn()  { echo -e "${YELLOW}[!]${NC} $*"; }
error() { echo -e "${RED}[x]${NC} $*"; exit 1; }

# ── Root check ──
if [ "$EUID" -ne 0 ]; then
    error "Please run as root: sudo ./install.sh"
fi

# ── Uninstall ──
if [ "$1" = "--remove" ] || [ "$1" = "--uninstall" ]; then
    info "Removing HazNet..."
    pip uninstall -y haznet 2>/dev/null || true
    # Remove new files
    rm -f /usr/local/bin/haznet-gui
    rm -f /usr/share/applications/haznet.desktop
    rm -f /usr/share/icons/hicolor/scalable/apps/haznet.svg
    rm -f /usr/share/polkit-1/actions/org.haznet.policy
    # Clean up old net-tune files too
    rm -f /usr/local/bin/net-tune-gui-launcher
    rm -f /usr/local/bin/net-tune-gui
    rm -f /usr/share/applications/net-tune.desktop
    rm -f /usr/share/icons/hicolor/scalable/apps/net-tune.svg
    rm -f /usr/share/polkit-1/actions/org.net-tune.policy
    pip uninstall -y net-tune 2>/dev/null || true
    update-desktop-database /usr/share/applications 2>/dev/null || true
    gtk-update-icon-cache /usr/share/icons/hicolor 2>/dev/null || true
    info "Done — HazNet removed."
    exit 0
fi

echo ""
echo -e "${CYAN}╔══════════════════════════════════╗${NC}"
echo -e "${CYAN}║      HazNet Installer v1.0       ║${NC}"
echo -e "${CYAN}║       by Hazza                   ║${NC}"
echo -e "${CYAN}╚══════════════════════════════════╝${NC}"
echo ""

# ── Step 1: Check dependencies ──
info "Checking dependencies..."

missing=()
command -v python3 >/dev/null 2>&1 || missing+=("python3")
command -v ethtool >/dev/null 2>&1 || missing+=("ethtool")
command -v ip      >/dev/null 2>&1 || missing+=("iproute2")

# Check PyQt6
python3 -c "import PyQt6" 2>/dev/null || missing+=("python-pyqt6")

if [ ${#missing[@]} -gt 0 ]; then
    warn "Missing dependencies: ${missing[*]}"
    if command -v pacman >/dev/null 2>&1; then
        info "Installing via pacman..."
        pacman -S --needed --noconfirm "${missing[@]}" 2>/dev/null || true
    elif command -v apt >/dev/null 2>&1; then
        info "Installing via apt..."
        for dep in "${missing[@]}"; do
            case "$dep" in
                python-pyqt6) apt install -y python3-pyqt6 2>/dev/null || pip install PyQt6 ;;
                iproute2) apt install -y iproute2 ;;
                *) apt install -y "$dep" 2>/dev/null || true ;;
            esac
        done
    elif command -v dnf >/dev/null 2>&1; then
        info "Installing via dnf..."
        for dep in "${missing[@]}"; do
            case "$dep" in
                python-pyqt6) dnf install -y python3-qt6 2>/dev/null || pip install PyQt6 ;;
                *) dnf install -y "$dep" 2>/dev/null || true ;;
            esac
        done
    else
        warn "Could not auto-install: ${missing[*]}"
        warn "Please install them manually and re-run."
    fi
fi

# ── Step 2: Remove old net-tune if present ──
if pip show net-tune >/dev/null 2>&1; then
    info "Removing old net-tune package..."
    pip uninstall -y net-tune 2>/dev/null || true
fi
rm -f /usr/local/bin/net-tune-gui-launcher /usr/local/bin/net-tune-gui 2>/dev/null || true

# ── Step 3: Install Python package ──
info "Installing HazNet Python package..."
cd "$SCRIPT_DIR"
pip install --break-system-packages . 2>/dev/null \
    || pip install . 2>/dev/null \
    || error "Failed to install Python package. Is pip available?"

# ── Step 4: Install launcher ──
info "Installing launcher..."
cat > /usr/local/bin/haznet-gui << 'LAUNCHER'
#!/bin/bash
# HazNet GUI launcher with automatic privilege elevation
# Copyright (c) 2025-2026 Hazza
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
LAUNCHER
chmod +x /usr/local/bin/haznet-gui

# ── Step 5: Install desktop entry ──
info "Installing desktop entry..."
install -Dm644 "$SCRIPT_DIR/haznet.desktop" \
    /usr/share/applications/haznet.desktop
update-desktop-database /usr/share/applications 2>/dev/null || true

# ── Step 6: Install icon ──
info "Installing icon..."
install -Dm644 "$SCRIPT_DIR/haznet.svg" \
    /usr/share/icons/hicolor/scalable/apps/haznet.svg
gtk-update-icon-cache /usr/share/icons/hicolor 2>/dev/null || true

# ── Step 7: Install polkit policy ──
info "Installing polkit policy..."
install -Dm644 "$SCRIPT_DIR/org.haznet.policy" \
    /usr/share/polkit-1/actions/org.haznet.policy

# ── Done ──
echo ""
info "Installation complete!"
echo ""
echo "  You can now:"
echo "    - Find 'HazNet' in your application menu"
echo "    - Run: haznet-gui        (GUI with auto-elevation)"
echo "    - Run: sudo haznet       (TUI mode)"
echo "    - Run: sudo haznet --help"
echo ""
echo "  To uninstall: sudo ./install.sh --remove"
echo ""
