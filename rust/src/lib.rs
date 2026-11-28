
mod input;
mod screen;
mod system;

use pyo3::prelude::*;

#[pymodule]
fn desktop_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(screen::capture, m)?)?;
    m.add_function(wrap_pyfunction!(input::move_mouse, m)?)?;
    m.add_function(wrap_pyfunction!(input::click, m)?)?;
    m.add_function(wrap_pyfunction!(input::type_text, m)?)?;
    m.add_function(wrap_pyfunction!(input::hotkey, m)?)?;
    m.add_function(wrap_pyfunction!(input::press_key, m)?)?;
    m.add_function(wrap_pyfunction!(system::platform_name, m)?)?;
    Ok(())
}
