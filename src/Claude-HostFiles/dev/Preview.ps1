$ErrorActionPreference='Stop'
Add-Type -AssemblyName PresentationFramework,PresentationCore,WindowsBase
$asm=[Reflection.Assembly]::LoadFrom((Join-Path $PWD.Path "ClaudeVM.exe"))
$stream=$asm.GetManifestResourceStream("Desktop.xaml")
try{$window=[Windows.Markup.XamlReader]::Load($stream)}finally{$stream.Dispose()}
if($window -isnot [Windows.Window]){throw 'Desktop root must be Window'}
foreach($name in 'Open','Stop','Send','Receive','Resolution','LoginControls','Profiles','Notice','Refresh'){
 if(!$window.FindName($name)){throw "Missing control $name"}
}
$screen=$window.Content
$size=[Windows.Size]::new(940,800)
$screen.Measure($size)
$screen.Arrange([Windows.Rect]::new($size))
$screen.UpdateLayout()
$bmp=[Windows.Media.Imaging.RenderTargetBitmap]::new(940,800,96,96,[Windows.Media.PixelFormats]::Pbgra32)
$bmp.Render($screen)
$png=[Windows.Media.Imaging.PngBitmapEncoder]::new()
$png.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bmp))
$out=[IO.File]::Create((Join-Path $PWD.Path 'preview.png'))
try{$png.Save($out)}finally{$out.Dispose()}
$window.Close()
'PASS: WPF startup view rendered offline; core controls found'
