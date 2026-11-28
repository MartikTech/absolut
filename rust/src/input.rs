
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use std::process::Command;

fn run(args: &[String]) -> PyResult<()> {
    let output = Command::new("ydotool")
        .args(args)
        .output()
        .map_err(|e| PyRuntimeError::new_err(format!(
            "Could not execute ydotool: {e}"
        )))?;

    if !output.status.success() {
        return Err(PyRuntimeError::new_err(
            String::from_utf8_lossy(&output.stderr).to_string()
        ));
    }

    Ok(())
}

#[cfg(target_os = "linux")]
fn keycode(key: &str) -> Option<u16> {
    match key.to_lowercase().as_str() {
        "esc" | "escape" => Some(1),
        "1" => Some(2), "2" => Some(3), "3" => Some(4),
        "4" => Some(5), "5" => Some(6), "6" => Some(7),
        "7" => Some(8), "8" => Some(9), "9" => Some(10),
        "0" => Some(11),
        "backspace" => Some(14),
        "tab" => Some(15),
        "q" => Some(16), "w" => Some(17), "e" => Some(18),
        "r" => Some(19), "t" => Some(20), "y" => Some(21),
        "u" => Some(22), "i" => Some(23), "o" => Some(24),
        "p" => Some(25),
        "enter" | "return" => Some(28),
        "ctrl" | "control" => Some(29),
        "a" => Some(30), "s" => Some(31), "d" => Some(32),
        "f" => Some(33), "g" => Some(34), "h" => Some(35),
        "j" => Some(36), "k" => Some(37), "l" => Some(38),
        "shift" => Some(42),
        "z" => Some(44), "x" => Some(45), "c" => Some(46),
        "v" => Some(47), "b" => Some(48), "n" => Some(49),
        "m" => Some(50),
        "alt" => Some(56),
        "space" => Some(57),
        "f1" => Some(59), "f2" => Some(60), "f3" => Some(61),
        "f4" => Some(62), "f5" => Some(63), "f6" => Some(64),
        "f7" => Some(65), "f8" => Some(66), "f9" => Some(67),
        "f10" => Some(68),
        "home" => Some(102),
        "up" => Some(103),
        "pageup" => Some(104),
        "left" => Some(105),
        "right" => Some(106),
        "end" => Some(107),
        "down" => Some(108),
        "pagedown" => Some(109),
        "delete" => Some(111),
        "f11" => Some(87),
        "f12" => Some(88),
        "super" | "win" | "meta" => Some(125),
        _ => None
    }
}

#[pyfunction]
pub fn move_mouse(x: i32, y: i32) -> PyResult<()> {
    #[cfg(target_os = "linux")]
    {
        run(&[
            "mousemove".into(),
            "--absolute".into(),
            x.to_string(),
            y.to_string()
        ])
    }

    #[cfg(not(target_os = "linux"))]
    {
        let _ = (x, y);
        Err(PyRuntimeError::new_err(
            "Mouse control is not implemented for this platform yet"
        ))
    }
}

#[pyfunction]
pub fn click(button: &str, clicks: u8) -> PyResult<()> {
    #[cfg(target_os = "linux")]
    {
        let code = match button.to_lowercase().as_str() {
            "left" => "0xC0",
            "right" => "0xC1",
            "middle" => "0xC2",
            _ => return Err(PyValueError::new_err("Invalid mouse button"))
        };

        if clicks == 0 || clicks > 20 {
            return Err(PyValueError::new_err("Invalid click count"));
        }

        run(&[
            "click".into(),
            "--repeat".into(),
            clicks.to_string(),
            code.into()
        ])
    }

    #[cfg(not(target_os = "linux"))]
    {
        let _ = (button, clicks);
        Err(PyRuntimeError::new_err(
            "Mouse control is not implemented for this platform yet"
        ))
    }
}

#[pyfunction]
pub fn type_text(text: &str) -> PyResult<()> {
    #[cfg(target_os = "linux")]
    {
        run(&["type".into(), text.to_string()])
    }

    #[cfg(not(target_os = "linux"))]
    {
        let _ = text;
        Err(PyRuntimeError::new_err(
            "Keyboard control is not implemented for this platform yet"
        ))
    }
}

#[pyfunction]
pub fn hotkey(keys: Vec<String>) -> PyResult<()> {
    #[cfg(target_os = "linux")]
    {
        if keys.is_empty() {
            return Err(PyValueError::new_err("No keys supplied"));
        }

        let codes: Vec<u16> = keys
            .iter()
            .map(|key| {
                keycode(key).ok_or_else(|| {
                    PyValueError::new_err(format!("Unsupported key: {key}"))
                })
            })
            .collect::<PyResult<Vec<_>>>()?;

        let mut args = vec!["key".to_string()];

        for code in &codes {
            args.push(format!("{code}:1"));
        }

        for code in codes.iter().rev() {
            args.push(format!("{code}:0"));
        }

        run(&args)
    }

    #[cfg(not(target_os = "linux"))]
    {
        let _ = keys;
        Err(PyRuntimeError::new_err(
            "Keyboard control is not implemented for this platform yet"
        ))
    }
}

#[pyfunction]
pub fn press_key(key: &str) -> PyResult<()> {
    hotkey(vec![key.to_string()])
}
