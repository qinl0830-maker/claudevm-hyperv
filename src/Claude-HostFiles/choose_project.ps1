param([switch]$Preview)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$data = [Console]::In.ReadToEnd() | ConvertFrom-Json
[Windows.Forms.Application]::EnableVisualStyles()
$form=New-Object Windows.Forms.Form
$form.Text='ClaudeVM · 项目工具授权'
$form.AutoScaleMode='Dpi'
$form.AutoScaleDimensions=New-Object Drawing.SizeF(96,96)
$form.ClientSize=New-Object Drawing.Size(720,568)
$form.StartPosition='CenterScreen'
$form.BackColor=[Drawing.ColorTranslator]::FromHtml('#FAF9F5')
$form.ForeColor=[Drawing.ColorTranslator]::FromHtml('#292722')
$form.Font=New-Object Drawing.Font('Microsoft YaHei UI',10)
$form.FormBorderStyle='FixedDialog'
$form.MaximizeBox=$false
function New-CvmLabel([string]$caption,[int]$x,[int]$y,[int]$width,[int]$height) {
 $control=New-Object Windows.Forms.Label
 $control.Text=$caption
 $control.UseMnemonic=$false
 $control.SetBounds($x,$y,$width,$height)
 $form.Controls.Add($control)
 return $control
}
$heading=New-CvmLabel '项目与工具' 24 18 230 40
$heading.Font=New-Object Drawing.Font('Microsoft YaHei UI',16,[Drawing.FontStyle]::Bold)
$status=New-CvmLabel '未检测到沙盒，项目命令不可用' 258 26 430 28
$status.TextAlign='TopRight'
if($data.backend -eq 'classic'){$status.Text='经典 Windows 沙盒 · 兼容模式'}
elseif($data.sandbox){$status.Text='已检测到 Windows Sandbox 命令入口'}
[void](New-CvmLabel '项目目录' 26 71 90 26)
$project=New-Object Windows.Forms.ComboBox
$project.DropDownStyle='DropDownList'
$project.SetBounds(112,66,432,33)
foreach($item in $data.projects){[void]$project.Items.Add($item.name)}
$form.Controls.Add($project)
function New-CvmButton([string]$label,[int]$x,[int]$y,[int]$width,[int]$h){
 $button=New-Object Windows.Forms.Button
 $button.Text=$label
 $button.SetBounds($x,$y,$width,$h)
 $form.Controls.Add($button)
 return $button
}
$create=New-CvmButton '新建项目' 558 63 134 36
$create.Add_Click({
 Add-Type -AssemblyName Microsoft.VisualBasic
 $name=[Microsoft.VisualBasic.Interaction]::InputBox('在 Projects 下创建一个空目录，默认关闭下载。','新建项目','').Trim()
 if($name){$form.Tag=@{action='create';name=$name};$form.DialogResult='OK'}
})
$refresh=New-CvmButton '刷新列表' 26 500 130 45
$refresh.Add_Click({$form.Tag=@{action='refresh';index=$project.SelectedIndex};$form.DialogResult='OK'})
$tasks=New-CvmLabel '' 26 138 660 26
$tasks.AutoEllipsis=$true
[void](New-CvmLabel '筛选工具' 26 183 88 28)
$filter=New-Object Windows.Forms.TextBox
$filter.SetBounds(112,178,432,34)
$form.Controls.Add($filter)
$total=New-CvmLabel '' 558 182 134 28
$total.TextAlign='TopRight'
$detail=New-CvmLabel '' 26 107 665 30
$table=New-Object Windows.Forms.ListView
$table.View='Details'
$table.FullRowSelect=$true
$table.HideSelection=$false
$table.SetBounds(26,221,666,210)
[void]$table.Columns.Add('工具',145)
[void]$table.Columns.Add('用途',206)
[void]$table.Columns.Add('清单版本',128)
[void]$table.Columns.Add('状态',158)
$form.Controls.Add($table)
$note='授权只控制新下载。已装工具供所有项目共用，项目命令仅在禁网沙箱内运行。'
if($data.backend -eq 'classic'){$note='每次任务单独打开禁网沙盒。启动时可能需要回应系统提示，请勿重复运行。'}
elseif(!$data.sandbox){$note='请检查 Windows 沙盒功能，再刷新列表。项目文件仍可管理。'}
[void](New-CvmLabel $note 26 447 666 45)
$action=New-Object Windows.Forms.Button
$action.SetBounds(482,500,210,45)
$action.FlatStyle='Flat'
$action.ForeColor=[Drawing.Color]::White
$action.BackColor=[Drawing.ColorTranslator]::FromHtml('#A7482D')
$action.Add_Click({ if($project.SelectedIndex -ge 0){$form.Tag=@{action='toggle';index=$project.SelectedIndex};$form.DialogResult='OK'} })
$form.Controls.Add($action)
$close=New-Object Windows.Forms.Button
$close.Text='关闭'
$close.SetBounds(353,500,110,45)
$close.DialogResult='Cancel'
$form.Controls.Add($close)
$form.CancelButton=$close
function Update-CvmProject {
 $item=$null
 $action.Enabled=$project.SelectedIndex -ge 0
 if ($action.Enabled){
  $item=$data.projects[$project.SelectedIndex]
  $detail.Text=$item.kind+'    ·    已保存任务 '+$item.tasks+' 个    ·    '+$(if($item.allowed){'已授权清单下载'}else{'清单下载关闭'})
  $action.Text=if($item.allowed){'撤销此项目下载授权'}else{'允许此项目清单下载'}
  $tasks.Text=if($item.tasks){'可复用任务    '+($item.task_names -join '、')}else{'还没有保存任务'}
 }else{
  $detail.Text='尚无项目。点击「新建项目」创建第一个项目。'
  $tasks.Text='新项目默认关闭下载'
  $action.Text='允许此项目清单下载'
 }
 $table.BeginUpdate()
 $table.Items.Clear()
 foreach($tool in $data.tools){
  $label=[string]$tool.state
  if($label -eq '清单' -and !$item.allowed){$label='需授权'}
  elseif($label -eq '清单'){$label='可申请下载'}
  if(!$data.sandbox){$label='沙盒不可用'}
  if(("$($tool.name) $($tool.use) $label").IndexOf($filter.Text.Trim(),[StringComparison]::OrdinalIgnoreCase) -lt 0){continue}
  $row=New-Object Windows.Forms.ListViewItem([string]$tool.name)
  [void]$row.SubItems.Add([string]$tool.use)
  [void]$row.SubItems.Add([string]$tool.version)
  [void]$row.SubItems.Add($label)
  [void]$table.Items.Add($row)
 }
 $table.EndUpdate()
 $total.Text=$table.Items.Count.ToString()+' 项工具'
}
$project.Add_SelectedIndexChanged({Update-CvmProject})
$filter.Add_TextChanged({Update-CvmProject})
if($project.Items.Count){
 $project.SelectedIndex=[Math]::Max(0,$project.Items.IndexOf([string]$data.selected))
}else{Update-CvmProject}
if($Preview){[Console]::Write($table.Items.Count)}
elseif($form.ShowDialog() -eq 'OK' -and $null -ne $form.Tag){[Console]::Write(($form.Tag | ConvertTo-Json -Compress))}
$form.Dispose()
