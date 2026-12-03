Attribute VB_Name = "Module3"
Option Explicit

Public Sub Spectrum_Function()

    Dim ws As Worksheet
    Dim outFolder As String, outPath As String
    Dim f As Integer

    '입력값
    Dim designName As String, site As String
    Dim zone As Long, siteIdx As Long
    Dim IE As Double, R As Double, S As Double, Sds As Double, Sd1 As Double, Fa As Double, Fv As Double

    '옵션/제어
    Dim eigenN As Long
    Dim rx As Long, ry As Long, rxPO As Long, ryPO As Long
    Dim m As Long, m2 As Long, drAngle As Long
    Dim DR As String, modeStr As String

    Dim i As Long, j As Long, rowIdx As Long
    Dim chkSF As Boolean, chkEigen As Boolean, chkSPLD As Boolean, chkPO As Boolean, chkPZ As Boolean

    '성능 옵션 백업/복구
    Dim prevCalc As XlCalculation, prevScreen As Boolean, prevEvents As Boolean, prevStatus As Variant
    On Error GoTo EH

    prevScreen = Application.ScreenUpdating
    prevEvents = Application.EnableEvents
    prevCalc = Application.Calculation
    prevStatus = Application.StatusBar

    Application.ScreenUpdating = False
    Application.EnableEvents = False
    Application.Calculation = xlCalculationManual
    Application.StatusBar = "Spectrum.txt 생성 중..."

    Set ws = ThisWorkbook.Worksheets("지진하중")

    '========================
    ' 출력 파일 준비
    '========================
    outFolder = "C:\TXT\"
    If DIR(outFolder, vbDirectory) = vbNullString Then MkDir outFolder
    outPath = outFolder & "Spectrum.txt"

    f = FreeFile
    Open outPath For Output As #f

    Print #f, "*UNIT    ; Unit System"
    Print #f, "kN    , MM, KCAL, C"

    '========================
    ' 입력값 읽기(빠르게)
    '========================
    With ws
        designName = CStr(.Range("C1").Value2)
        zone = CLng(.Range("C2").Value2)

        IE = CDbl(.Range("B3").Value2)
        R = CDbl(.Range("D3").Value2)
        S = CDbl(.Range("B4").Value2)

        site = UCase$(Trim$(CStr(.Range("D4").Value2)))

        Sds = CDbl(.Range("B5").Value2)
        Fa = CDbl(.Range("D5").Value2)
        Sd1 = CDbl(.Range("B6").Value2)
        Fv = CDbl(.Range("D6").Value2)

        chkPZ = CBool(.Range("G3").Value2)     'PANEL-ZONE,LOADTOMASS,SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS, DGN-CONC
        chkSF = CBool(.Range("G4").Value2)     'Spectrum Function 출력 여부
        chkEigen = CBool(.Range("G5").Value2)  'Eigen 출력 여부
        chkSPLD = CBool(.Range("G6").Value2)   'Spectrum Load Case 출력 여부
        chkPO = CBool(.Range("G7").Value2)     'PO 포함 여부

        eigenN = CLng(.Range("F1").Value2)

        rx = CLng(.Range("F2").Value2)
        ry = CLng(.Range("F3").Value2)
        rxPO = CLng(.Range("F4").Value2)
        ryPO = CLng(.Range("F5").Value2)
    End With

    '========================
    ' 1) PANEL-ZONE,LOADTOMASS,SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS, DGN-CONC
    '========================
    If chkPZ Then
    
        Print #f, ""
        Print #f, "*PANEL-ZONE"
        Print #f, "YES, 0.5, 2"
        
        Print #f, ""
        Print #f, "*LOADTOMASS    ; Load to Mass"
        Print #f, "XY, YES, YES, YES, YES, 9806"
        Print #f, "DL, 1"
        
        
        Print #f, ""
        Print #f, "*SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS"
        Print #f, "DL, 1"
        Print #f, "LL, 0.25"
        
        Print #f, ""
        Print #f, "*DGN-CONC"
        Print #f, "CODE=KDS 41 20 : 2022, 0, 0, 0, 1, 0, , , , , "
        If ws.Range("C7") = "설계기준" Then
            Print #f, "NO, 0.85, 0.85, 0.7, 0.65, 0.75, 1, 1, , NO, 0, 4.5, 1.2, 0, , 0, NO, 1, 1, YES, 0, NO, 0"
        ElseIf ws.Range("C7") = "진단기준" Then
            Print #f, "NO, 1, 1, 0.85, 0.8, 0.8, 1, 1, , NO, 0, 4.5, 1.2, 0, , 0, NO, 1, 1, YES, 0, NO, 0"
        ElseIf ws.Range("C7") = "내진기준" Then
            Print #f, "NO, 1, 1, 1, 1, 1, 1, 1, , NO, 0, 4.5, 1.2, 0, , 0, NO, 1, 1, YES, 0, NO, 0"
        End If
        Print #f, "YES, YES, YES, YES, YES, YES, YES, YES, YES, YES, YES, YES, YES, YES, YES, 0"
        
    End If
    
    '========================
    ' 2) Spectrum Function
    '========================
    If chkSF Then

        Select Case site
            Case "S1": siteIdx = 0
            Case "S2": siteIdx = 1
            Case "S3": siteIdx = 2
            Case "S4": siteIdx = 3
            Case "S5": siteIdx = 4
            Case Else
                Err.Raise vbObjectError + 101, , "Site 값이 S1~S5가 아닙니다: " & site
        End Select

        Print #f, ""
        Print #f, "*SFUNCTION    ; Spectrum Function"
        Print #f, "FUNC=" & designName & ", 1, 0, 1, 9806, 0.05, """ & _
                    designName & " : Zone=" & zone & ", S=" & S & ", Site=" & site & _
                    ", Fa=" & Format$(Fa, "0.000") & ", Fv=" & Format$(Fv, "0.000") & _
                    ", Sds=" & Format$(Sds, "0.000") & ", Sd1=" & Format$(Sd1, "0.000") & _
                    ", Ie=" & IE & ", R=" & R & """, " & R

        Print #f, designName & ", 0, " & siteIdx & ", " & S & ", " & Fa & ", " & Fv & _
                    ", " & Format$(Sds, "0.000000") & ", " & Format$(Sd1, "0.000000") & _
                    ", " & IE & ", " & R & ", 6"

        rowIdx = 0
        Do While Len(Trim$(CStr(ws.Range("I2").Offset(rowIdx, 0).Value2))) > 0
            Print #f, Format$(ws.Range("I2").Offset(rowIdx, 0).Value2, "0.000000") & ", " & _
                      Format$(ws.Range("J2").Offset(rowIdx, 0).Value2, "0.000000000000")
            rowIdx = rowIdx + 1
        Loop
    End If

    '========================
    ' 3) Eigenvalue Analysis Control
    '========================
    If chkEigen Then
        Print #f, ""
        Print #f, "*EIGEN-CTRL    ; Eigenvalue Analysis Control"
        Print #f, "LANCZOS , " & eigenN & ", 20, 1, 0.0000000001, No, 0, 0, No"
    End If

    '========================
    ' 4) Spectrum Load Cases
    '========================
    If chkSPLD Then

        If chkPO Then
            m2 = 4
        Else
            m2 = 2
        End If

        Print #f, ""
        Print #f, "*SPLDCASE    ; Spectrum Load Cases"

        For i = 1 To m2

            Select Case i
                Case 1
                    DR = "Rx": drAngle = 0: m = rx
                Case 2
                    DR = "Ry": drAngle = 90: m = ry
                Case 3
                    DR = "Rx_PO": drAngle = 0: m = rxPO
                Case 4
                    DR = "Ry_PO": drAngle = 90: m = ryPO
            End Select

            If i = 1 Or i = 2 Then
                '1~m까지 YES
                modeStr = BuildModeString(eigenN, m, True)
            Else
                'm만 YES
                modeStr = BuildModeString(eigenN, m, False)
            End If

            Print #f, "NAME=" & DR & ", XY, " & drAngle & ", 1, 1, NO, YES, LOG,"
            Print #f, "CQC, No, 0, YES, No, 0, No, 1.2"
            Print #f, designName
            Print #f, modeStr
            Print #f, "0, YES, 5, YES, NO"
            Print #f, ""
        Next i
    End If

CleanExit:
    On Error Resume Next
    If f <> 0 Then Close #f

    Application.StatusBar = prevStatus
    Application.Calculation = prevCalc
    Application.EnableEvents = prevEvents
    Application.ScreenUpdating = prevScreen

    On Error GoTo 0

    Shell "cmd /c ""notepad.exe """ & outPath & """", vbHide
    Exit Sub

EH:
    MsgBox "오류: " & Err.Number & vbCrLf & Err.Description, vbExclamation
    Resume CleanExit

End Sub

'============================================================
' Mode 문자열 생성
'   - isRangeMode=True  : 1~m까지 YES, 나머지 NO
'   - isRangeMode=False : m만 YES, 나머지 NO
'   출력 예: YES,1,NO,1,NO,1 ...
'============================================================
Private Function BuildModeString(ByVal eigenN As Long, ByVal m As Long, ByVal isRangeMode As Boolean) As String

    Dim arr() As String
    Dim j As Long, idx As Long
    Dim yn As String

    If eigenN <= 0 Then
        BuildModeString = ""
        Exit Function
    End If

    ReDim arr(1 To eigenN * 2)

    idx = 1
    For j = 1 To eigenN

        If isRangeMode Then
            yn = IIf(j <= m, "YES", "NO")
        Else
            yn = IIf(j = m, "YES", "NO")
        End If

        arr(idx) = yn
        arr(idx + 1) = "1"
        idx = idx + 2
    Next j

    BuildModeString = Join(arr, ",")

End Function

