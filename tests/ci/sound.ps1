# CI only: the GitHub machine has no sound card, so add a virtual one (Scream 3.6, open source) to this throw-away machine.
$ErrorActionPreference = 'Stop'
Set-Service Audiosrv -StartupType Automatic; Start-Service Audiosrv
$d = "$env:RUNNER_TEMP\scream"
Invoke-WebRequest https://github.com/duncanthrax/scream/releases/download/3.6/Scream3.6.zip -OutFile "$d.zip"
if ((Get-FileHash "$d.zip").Hash -ne '25EA5E778B4E6995A98D448B9B5F6D321F681663F1AEEEC69D8E63183D008B19') { throw 'unexpected file' }
Expand-Archive "$d.zip" $d -Force
$store = [System.Security.Cryptography.X509Certificates.X509Store]::new('TrustedPublisher', 'LocalMachine')
$store.Open('ReadWrite')
$store.Add((Get-AuthenticodeSignature "$d\Install\driver\Scream.sys").SignerCertificate); $store.Close()
& "$d\Install\helpers\devcon.exe" install "$d\Install\driver\Scream.inf" '*Scream'
Start-Sleep 5
Get-CimInstance Win32_SoundDevice | Select-Object Name, Status | Out-String
