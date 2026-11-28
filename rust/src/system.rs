
use pyo3::prelude::*;

#[pyfunction]
pub fn platform_name() -> String {
    #[cfg(target_os = "linux")]
    {
        if std::env::var("WAYLAND_DISPLAY").is_ok() {
            return "Linux Wayland".into();
        }

        if std::env::var("DISPLAY").is_ok() {
            return "Linux X11".into();
        }

        return "Linux".into();
    }

    #[cfg(target_os = "windows")]
    {
        return "Windows".into();
    }

    #[cfg(target_os = "macos")]
    {
        return "macOS".into();
    }

    #[allow(unreachable_code)]
    "Unknown".into()
}
