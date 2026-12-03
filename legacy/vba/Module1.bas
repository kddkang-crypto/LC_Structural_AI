Attribute VB_Name = "Module1"
Sub 고차모드_판정()
    
    Dim wsA, wsB, wsC As Worksheet
    Dim a, b, c As Integer
    Dim strA As String
    
    Application.ScreenUpdating = 0
    
    Set wsA = Sheets("Story")
    Set wsB = Sheets("Input")
    Set wsC = Sheets("고차모드")
    
    a = wsA.Range("A100").End(xlUp).Row
    
    Do Until wsA.Range("C1").Offset(c, 0) <= 0
    
        c = c + 1
    
    Loop

    wsC.Range("A4:I100").ClearContents
    
    For b = 1 To c
        
        If wsC.Range("B4").Offset(b - 2, 0) = wsB.Range("H2").Offset(b, 0) Then
        
            Else
            
            strA = wsA.Range("B1").Offset(b, 0)
        
            wsC.Range("A4").Offset(b - 1, 0) = strA                                 '고차모드 층 정보 입력
            wsC.Range("B4").Offset(b - 1, 0) = wsB.Range("H2").Offset(b, 0)         'Rx-90%이상 질량참여율 Story Shear
            wsC.Range("C4").Offset(b - 1, 0) = wsB.Range("I2").Offset(b + a * 2, 0) 'Ry-90%이상 질량참여율 Story Shear
            wsC.Range("D4").Offset(b - 1, 0) = wsB.Range("H2").Offset(b + a, 0)     'Rx-1차모드 고려 Story Shear
            wsC.Range("G4").Offset(b - 1, 0) = wsB.Range("I2").Offset(b + a * 3, 0) 'Ry-1차모드 고려 Story Shear
        
            wsC.Range("E4").Offset(b - 1, 0).FormulaR1C1 = "=IF(RC1="""","""",IF(RC[-3]=0,0,RC[-3]/RC[-1]))"                    'X방향 Ratio
            wsC.Range("F4").Offset(b - 1, 0).FormulaR1C1 = "=IF(RC[-5]="""","""",IF(RC[-1]>130%,""고차모드"",""저차모드""))"    'X방향 지배모드 판정
            wsC.Range("H4").Offset(b - 1, 0).FormulaR1C1 = "=IF(RC1="""","""",IF(RC[-5]=0,0,RC[-5]/RC[-1]))"                    'Y방향 Ratio
            wsC.Range("I4").Offset(b - 1, 0).FormulaR1C1 = "=IF(RC[-8]="""","""",IF(RC[-1]>130%,""고차모드"",""저차모드""))"    'Y방향 지배모드 판정
            
        End If
        
    Next b
    
    Application.ScreenUpdating = 1
    
End Sub


