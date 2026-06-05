# device_manager.py
import subprocess
import logging
import time

logger = logging.getLogger("DeviceManager")

def _run_powershell(action):
    """Disable or enable the first Xbox controller found."""
    script = f'''
    $controller = Get-PnpDevice | Where-Object {{ $_.FriendlyName -like "*Xbox*Controller*" -and $_.Class -eq "HIDClass" }}
    if ($controller) {{
        if ("{action}" -eq "disable") {{
            Disable-PnpDevice -InstanceId $controller.InstanceId -Confirm:$false
            Write-Output "Disabled"
        }} elseif ("{action}" -eq "enable") {{
            Enable-PnpDevice -InstanceId $controller.InstanceId -Confirm:$false
            Write-Output "Enabled"
        }}
    }} else {{
        Write-Output "NotFound"
    }}
    '''
    try:
        result = subprocess.run(
            ["powershell", "-Command", script],
            capture_output=True,
            text=True,
            timeout=10
        )
        output = result.stdout.strip()
        if "Disabled" in output or "Enabled" in output:
            logger.info(f"Controller {action}d successfully")
            return True
        elif "NotFound" in output:
            logger.warning("Xbox controller not found")
            return False
        else:
            logger.error(f"PowerShell error: {result.stderr}")
            return False
    except Exception as e:
        logger.error(f"Failed to run PowerShell: {e}")
        return False

def disable_physical_controller():
    """Disable the physical Xbox controller."""
    return _run_powershell("disable")

def enable_physical_controller():
    """Enable the physical Xbox controller."""
    return _run_powershell("enable")

def is_physical_controller_enabled():
    """Check if physical controller is currently enabled (by querying PnP state)."""
    script = '''
    $controller = Get-PnpDevice | Where-Object { $_.FriendlyName -like "*Xbox*Controller*" -and $_.Class -eq "HIDClass" }
    if ($controller) {
        Write-Output $controller.Status
    } else {
        Write-Output "NotFound"
    }
    '''
    try:
        result = subprocess.run(
            ["powershell", "-Command", script],
            capture_output=True,
            text=True,
            timeout=5
        )
        status = result.stdout.strip()
        return status == "OK"
    except:
        return False