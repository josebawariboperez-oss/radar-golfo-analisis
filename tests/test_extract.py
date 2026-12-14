from radar.extract import validar_cifras

TEXTO = ("The IMF now expects Saudi Arabia's real GDP to grow 3.1% in 2027, down from 3.5%. "
         "The kingdom's budget deficit reached SAR 58.7 billion in the third quarter.")


def test_cita_correcta():
    c = [{"indicador": "PIB", "valor": 3.1, "unidad": "%", "periodo": "2027", "pais": "SA",
          "cita": "Saudi Arabia's real GDP to grow 3.1% in 2027"}]
    assert len(validar_cifras(c, TEXTO)) == 1


def test_cita_inventada():
    c = [{"indicador": "PIB", "valor": 4.0, "unidad": "%", "periodo": "2027", "pais": "SA",
          "cita": "GDP to grow 4.0% in 2027"}]
    assert validar_cifras(c, TEXTO) == []


def test_valor_no_en_cita():
    c = [{"indicador": "Déficit", "valor": 60, "unidad": "SAR bn", "periodo": "T3", "pais": "SA",
          "cita": "budget deficit reached SAR 58.7 billion"}]
    assert validar_cifras(c, TEXTO) == []


def test_decimal_ok():
    c = [{"indicador": "Déficit", "valor": "58.7", "unidad": "SAR bn", "periodo": "T3 2026", "pais": "SA",
          "cita": "budget deficit reached SAR 58.7 billion in the third quarter"}]
    assert validar_cifras(c, TEXTO)[0]["valor"] == 58.7


def test_digitos_arabes():
    texto = "توقع صندوق النقد نمو الاقتصاد السعودي بنسبة ٣٫١٪ في عام ٢٠٢٧"
    c = [{"indicador": "PIB", "valor": 3.1, "unidad": "%", "periodo": "2027", "pais": "SA",
          "cita": "نمو الاقتصاد السعودي بنسبة ٣٫١٪ في عام ٢٠٢٧"}]
    assert len(validar_cifras(c, texto)) == 1
