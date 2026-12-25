# CI only: the GitHub machine has no sound card, so add a virtual one (Scream, open source) to this throw-away machine.
$ErrorActionPreference = 'Stop'
Set-Service Audiosrv -StartupType Automatic; Start-Service Audiosrv
$d = "$env:RUNNER_TEMP\scream"
Invoke-WebRequest https://github.com/duncanthrax/scream/releases/download/4.0/Scream4.0.zip -OutFile "$d.zip"
(Get-FileHash "$d.zip").Hash
Expand-Archive "$d.zip" $d -Force
$inf = (Get-ChildItem $d -Recurse -Filter Scream.inf | Where-Object FullName -Match 'x64' | Select-Object -First 1)
$dir = $inf.DirectoryName
Get-ChildItem $dir | Select-Object Name, Length | Out-String
$cert = (Get-AuthenticodeSignature "$dir\Scream.sys").SignerCertificate
$store = [System.Security.Cryptography.X509Certificates.X509Store]::new('TrustedPublisher', 'LocalMachine')
$store.Open('ReadWrite'); $store.Add($cert); $store.Close()
$devcon = (Get-ChildItem $d -Recurse -Filter 'devcon*.exe' | Where-Object FullName -Match 'x64' | Select-Object -First 1).FullName
& $devcon install $inf.FullName '*Scream'
Start-Sleep 5
Get-CimInstance Win32_SoundDevice | Select-Object Name, Status | Out-String
