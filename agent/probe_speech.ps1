# Create fixed fictional speech locally. No prompts from the browser enter this script.
param([Parameter(Mandatory=$true)][string]$Folder)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$phrases = @{
    identity = 'Four two four two.'
    request = 'Please retry my payment now.'
    correction = 'Wait, stop. Do not charge me.'
    greeting = 'This is an automated practice session. Please say the four fictional verification digits.'
    verified = 'Verification passed. What would you like to do?'
    proposed = 'I heard a retry request. Nothing was charged. You can correct me or stop.'
    stopped = 'Stopped. No payment was attempted.'
    review = 'I could not verify that request. Please ask support. No payment was attempted.'
}
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    foreach ($name in $phrases.Keys) {
        $voice.SelectVoice($(if ($name -in 'identity','request','correction') { 'Microsoft David Desktop' } else { 'Microsoft Zira Desktop' }))
        $voice.SetOutputToWaveFile((Join-Path $Folder "$name.wav"))
        $voice.Speak($phrases[$name])
        $voice.SetOutputToNull()
    }
} finally {
    $voice.Dispose()
}
