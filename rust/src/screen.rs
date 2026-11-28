
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use std::fs;
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};

static COUNTER: AtomicU64 = AtomicU64::new(0);

fn temporary_path() -> std::path::PathBuf {
    std::env::temp_dir().join(format!(
        "desktop-agent-{}-{}.png",
        std::process::id(),
        COUNTER.fetch_add(1, Ordering::Relaxed)
    ))
}

fn read_image(path: &std::path::Path) -> PyResult<(Vec<u8>, u32, u32)> {
    let bytes = fs::read(path)
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;

    let image = image::load_from_memory(&bytes)
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;

    Ok((bytes, image.width(), image.height()))
}

#[cfg(target_os = "linux")]
#[pyfunction]
pub fn capture() -> PyResult<(Vec<u8>, u32, u32)> {
    let path = temporary_path();

    let result = Command::new("spectacle")
        .args([
            "--background",
            "--nonotify",
            "--fullscreen",
            "--pointer",
            "--output",
        ])
        .arg(&path)
        .output()
        .map_err(|e| PyRuntimeError::new_err(format!(
            "Could not start Spectacle: {e}"
        )))?;

    if !result.status.success() {
        return Err(PyRuntimeError::new_err(
            String::from_utf8_lossy(&result.stderr).to_string()
        ));
    }

    let result = read_image(&path);
    let _ = fs::remove_file(path);
    result
}

#[cfg(target_os = "windows")]
#[pyfunction]
pub fn capture() -> PyResult<(Vec<u8>, u32, u32)> {
    let path = temporary_path();
    let escaped = path.to_string_lossy().replace('\'', "''");

    let script = format!(
        "Add-Type -AssemblyName System.Windows.Forms; \
         Add-Type -AssemblyName System.Drawing; \
         $b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; \
         $i=New-Object System.Drawing.Bitmap($b.Width,$b.Height); \
         $g=[System.Drawing.Graphics]::FromImage($i); \
         $g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); \
         $i.Save('{}',[System.Drawing.Imaging.ImageFormat]::Png); \
         $g.Dispose(); $i.Dispose()",
        escaped
    );

    let output = Command::new("powershell.exe")
        .args(["-NoProfile", "-NonInteractive", "-Command", &script])
        .output()
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;

    if !output.status.success() {
        return Err(PyRuntimeError::new_err(
            String::from_utf8_lossy(&output.stderr).to_string()
        ));
    }

    let result = read_image(&path);
    let _ = fs::remove_file(path);
    result
}

#[cfg(not(any(target_os = "linux", target_os = "windows")))]
#[pyfunction]
pub fn capture() -> PyResult<(Vec<u8>, u32, u32)> {
    Err(PyRuntimeError::new_err(
        "Screen capture is not implemented for this platform"
    ))
}
