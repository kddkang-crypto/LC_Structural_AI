Attribute VB_Name = "Module2"
Option Explicit

Public Enum SeismicMode
    smOrthogonal30 = 1
    smNormal = 2
    smSingle = 3
End Enum

'============================================================
' 호출용(기존 매크로 이름 유지)
'============================================================
Public Sub 지진하중()  '가력방향 + 직교(30%) 반영
    GenerateSeismicLoadFile smOrthogonal30
End Sub

Public Sub 지진하중2() '일반적인 방법(기존 지진하중2 로직 유지)
    GenerateSeismicLoadFile smNormal
End Sub

Public Sub 지진하중3() '단일방향만(Ex는 Rx만 / Ey는 Ry만)
    GenerateSeismicLoadFile smSingle
End Sub

Private Sub GenerateSeismicLoadFile(ByVal Mode As SeismicMode)

    Dim wsA As Worksheet, wsB As Worksheet, wsC As Worksheet
    Dim a As Long, b As Long
    Dim rx As Double, ry As Double, No As Double, x As Double, y As Double, z As Double, Step As Double, Disp As Double
    Dim strA As String

    Dim outFolder As String, outPath As String
    Dim f As Integer

    '=== 성능 옵션(원복 보장) ===
    Dim prevCalc As XlCalculation
    Dim prevScreen As Boolean, prevEvents As Boolean
    Dim prevStatus As Variant

    Application.ScreenUpdating = False

    On Error GoTo EH

    Set wsA = ThisWorkbook.Worksheets("Story")
    Set wsB = ThisWorkbook.Worksheets("Input")
    Set wsC = ThisWorkbook.Worksheets("고차모드")

    '층 개수 a 산정 (B1부터 연속)
    a = 0
    Do While Len(Trim$(CStr(wsA.Range("B1").Offset(a, 0).Value2))) > 0
        a = a + 1
    Loop
    If a < 2 Then Err.Raise vbObjectError + 1, , """Stroy"" 시트 B1 아래 층 정보가 부족합니다."
    
    No = wsC.Range("L16")
    x = wsC.Range("P17") / 1000
    y = wsC.Range("Q17") / 1000
    z = wsC.Range("L17") / 1000
    
    Step = wsC.Range("L14")
    Disp = wsC.Range("L15") / 1000

    '출력 경로 고정
    outFolder = "C:\TXT\"
    If DIR(outFolder, vbDirectory) = vbNullString Then MkDir outFolder
    outPath = outFolder & "Seismic_Load.txt"

    '파일 열기
    f = FreeFile
    Open outPath For Output As #f

    '----------------------------
    ' 공통 헤더
    '----------------------------
    Print #f, "*UNIT    ; Unit System"
    Print #f, "kN    , M, KCAL, C"

    Print #f, ""

    Print #f, "*LOADCOMB    ; Combinations"
    Print #f, "NAME=1.0(D)+0.25(L), GEN, ACTIVE, 0, 0, , 0, 0, 0, 1"
    Print #f, "        ST , DL, 1, ST, LL, 0.25"

    Print #f, ""
    
    Print #f, "*STLDCASE    ; Static Load Cases"
    Print #f, "   Ex_PO   , USER , "
    Print #f, "   Ey_PO   , USER , "

    '----------------------------
    ' Ex_PO
    '----------------------------
    Print #f, ""
    Print #f, "*USE-STLD, Ex_PO"
    Print #f, ""
    Print #f, "*SEIS    ; Static Seismic Loads"
    Print #f, "   CODE=KDS(41-17-00:2019), 1, 1, NONE, NONE, NO, NO, , 0"
    Print #f, "   0, 0.22, 1, 1.4976, NO, 1.38, 1.38, 0.506, 0.2024, 1, 1.2, 1, 0, 0, 0, 0, 4, 4"

    DoEvents

    For b = 0 To a - 2

        '원 코드 조건 유지: D2.Offset(b+a) - 1 > 0
        If GetDbl(wsB.Range("D2").Offset(b + a, 0).Value2) - 1# > 0# Then

            strA = CStr(wsA.Range("B1").Offset(b, 0).Value2)

            ComputeRxRy Mode, True, wsB, a, b, rx, ry

            Print #f, "   " & strA & "  , ," & rx & "," & ry & ", 0"
        End If

        If (b Mod 30) = 0 Then DoEvents
    Next b

    Print #f, ""
    Print #f, "; End of data for load case [Ex_PO] -------------------------"

    '----------------------------
    ' Ey_PO
    '----------------------------
    Print #f, ""
    Print #f, "*USE-STLD, Ey_PO"
    Print #f, ""
    Print #f, "*SEIS    ; Static Seismic Loads"
    Print #f, "   CODE=KDS(41-17-00:2019), 1, 1, NONE, NONE, NO, NO, , 0"
    Print #f, "   0, 0.22, 1, 1.4976, NO, 1.38, 1.38, 0.506, 0.2024, 1, 1.2, 1, 0, 0, 0, 0, 4, 4"

    DoEvents

    For b = 0 To a - 2

        If GetDbl(wsB.Range("D2").Offset(b + a, 0).Value2) - 1# > 0# Then

            strA = CStr(wsA.Range("B1").Offset(b, 0).Value2)

            ComputeRxRy Mode, False, wsB, a, b, rx, ry

            Print #f, "   " & strA & "  , ," & rx & "," & ry & ", 0"
        End If

        If (b Mod 30) = 0 Then DoEvents
    Next b

    Print #f, ""
    Print #f, "; End of data for load case [Ey_PO] -------------------------"
    
     If wsC.Range("L10").Value = True Then
        
        If wsC.Range("M11").Value = True Then
            '----------------------------
            ' Node
            '----------------------------
            Print #f, ""
            Print #f, "*NODE    ; Nodes"
            Print #f, "  " & No & ", " & x & ", " & y & ", " & z
        End If
        
        If wsC.Range("L11").Value = True Then
            '----------------------------
            ' Pushover Global Control
            '----------------------------
            Print #f, ""
            Print #f, "*PUSHOVER-CTRL    ; Pushover Global Control"
            Print #f, "   0, YES, 15, 15, YES, NO, NO, 0.001, 0.001, 0.001, NO, YES, NO, 0, NO, YES, NO, NO, 0, 0, NO, NO, NO, 1, YES, 15, 15, NO, AUTO, 8, 1, 0.4, YES, 3, YES, YES, YES"
            Print #f, "   YES, 0.1, 0.1, 0.05, 0.05"
            Print #f, "   YES, 0.05, 0.05"
            Print #f, "   I, NO, YES, YES, NO, NO, 1, 1, 0, 15, 15, 8, 1"
            Print #f, "   DL, 1, LL, 0.25"
            Print #f, "   1, 1"
        End If
        
        If wsC.Range("L12").Value = True Then
            '----------------------------
            ' PO_X(+)
            '----------------------------
            Print #f, ""
            Print #f, "*PUSHOVER-LOAD   ; Pushover Load Cases"
            Print #f, "   NAME=PO_X(+), "
            Print #f, "        " & Step & ", YES, YES, DISP, YES, NO, NO, 20"
            Print #f, "        MNODE, " & No & ", DX, " & Disp
            Print #f, "        YES, 10, STATIC, YES, NO, NO, 10, 10"
            Print #f, "        Ex_PO, 1"
        End If
            
        If wsC.Range("M12").Value = True Then
            
            '----------------------------
            ' PO_X(-)
            '----------------------------
            Print #f, ""
            Print #f, "*PUSHOVER-LOAD   ; Pushover Load Cases"
            Print #f, "   NAME=PO_X(-), "
            Print #f, "        " & Step & ", YES, YES, DISP, YES, NO, NO, 20"
            Print #f, "        MNODE, " & No & ", DX, " & -Disp
            Print #f, "        YES, 10, STATIC, YES, NO, NO, 10, 10"
            Print #f, "        Ex_PO, 1"
            
        End If
            
        If wsC.Range("L13").Value = True Then
            
            '----------------------------
            ' PO_Y(+)
            '----------------------------
            Print #f, ""
            Print #f, "*PUSHOVER-LOAD   ; Pushover Load Cases"
            Print #f, "   NAME=PO_Y(+), "
            Print #f, "        " & Step & ", YES, YES, DISP, YES, NO, NO, 20"
            Print #f, "        MNODE, " & No & ", DY, " & Disp
            Print #f, "        YES, 10, STATIC, YES, NO, NO, 10, 10"
            Print #f, "        Ey_PO, 1"
            
        End If
            
        If wsC.Range("M13").Value = True Then
            
            '----------------------------
            ' PO_Y(-)
            '----------------------------
            Print #f, ""
            Print #f, "*PUSHOVER-LOAD   ; Pushover Load Cases"
            Print #f, "   NAME=PO_Y(-), "
            Print #f, "        " & Step & ", YES, YES, DISP, YES, NO, NO, 20"
            Print #f, "        MNODE, " & No & ", DY, " & -Disp
            Print #f, "        YES, 10, STATIC, YES, NO, NO, 10, 10"
            Print #f, "        Ey_PO, 1"
            
        End If
                
    End If
    
    '단위 변경(마무리)
    Print #f, ""
    Print #f, "*UNIT    ; Unit System"
    Print #f, "kN    , MM, KCAL, C"

    Close #f

    DoEvents
    
    Shell "cmd /c ""notepad.exe """ & outPath & """", vbHide

CleanExit:
    Application.ScreenUpdating = prevScreen
    Exit Sub

EH:
    On Error Resume Next
    If f <> 0 Then Close #f
    On Error GoTo 0
    MsgBox "오류: " & Err.Number & vbCrLf & Err.Description, vbExclamation
    Resume CleanExit

End Sub


'============================================================
' 모드별 Rx/Ry 계산(기존 3개 매크로의 로직을 그대로 분기)
'============================================================
Private Sub ComputeRxRy(ByVal Mode As SeismicMode, ByVal isEx As Boolean, _
                        ByVal wsB As Worksheet, ByVal a As Long, ByVal b As Long, _
                        ByRef rx As Double, ByRef ry As Double)

    Dim E_main As Double, E_ortho As Double
    Dim F_main As Double, F_ortho As Double

    '원 코드의 참조 형태를 그대로 사용
    E_main = GetDbl(wsB.Range("D2").Offset(b + a, 0).Value2)
    E_ortho = GetDbl(wsB.Range("D2").Offset(b + a * 3, 0).Value2)

    F_main = GetDbl(wsB.Range("E2").Offset(b + a, 0).Value2)
    F_ortho = GetDbl(wsB.Range("E2").Offset(b + a * 3, 0).Value2)

    Select Case Mode

        Case smOrthogonal30
            '지진하중()
            If isEx Then
                rx = E_main + E_ortho * 0.3
                ry = F_main + F_ortho * 0.3
            Else
                rx = E_main * 0.3 + E_ortho
                ry = F_main * 0.3 + F_ortho
            End If

        Case smNormal
            '지진하중2()
            If isEx Then
                rx = E_main
                ry = F_ortho * 0.3
            Else
                rx = E_main * 0.3
                ry = F_ortho
            End If

        Case smSingle
            '지진하중3()
            If isEx Then
                rx = E_main
                ry = 0#
            Else
                rx = 0#
                ry = F_ortho
            End If

        Case Else
            rx = 0#: ry = 0#
    End Select

End Sub


'============================================================
' 숫자 변환 안전(빈칸/문자면 0)
'============================================================
Private Function GetDbl(ByVal v As Variant) As Double
    If IsNumeric(v) Then
        GetDbl = CDbl(v)
    Else
        GetDbl = 0#
    End If
End Function


