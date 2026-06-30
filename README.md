# Trabalho de Redes - UDP confiavel em Python

Esta pasta contem dois programas principais:

- `sender.py`: transmissor do arquivo.
- `receiver.py`: receptor do arquivo.

O modulo `udp_common.py` guarda apenas codigo compartilhado do protocolo, como cabecalho, CRC32 e metadados.

## O que foi implementado

- Socket UDP em Python.
- Handshake inicial de 3 etapas: `SYN`, `SYN-ACK`, `ACK`.
- Pacotes `DATA` com payload padrao de `1024` bytes.
- Cabecalho proprio com tipo, identificador de conexao, numero de sequencia, ACK, tamanho e checksum.
- Checksum CRC32 calculado sobre cabecalho e payload.
- ACKs cumulativos enviados pelo receptor.
- Timeout e retransmissao no transmissor.
- RTO calculado dinamicamente por amostras de RTT, usando media suavizada e variacao do RTT.
- Backoff do timeout quando ocorre perda.
- Simulacao de erro por probabilidade ou por tecla no transmissor.
- Verificacao final opcional com SHA-256 do arquivo completo.

## Como executar

Abra dois terminais nesta pasta.

Terminal 1, receptor:

```powershell
python receiver.py --port 9000 --output-dir received
```

Terminal 2, transmissor:

```powershell
python sender.py .\arquivo_grande.bin 127.0.0.1 --port 9000
```

Para criar um arquivo de teste de 30 MB no Windows:

```powershell
fsutil file createnew arquivo_grande.bin 31457280
```

## Simulacao de erros

Perda e corrupcao aleatorias:

```powershell
python sender.py .\arquivo_grande.bin 127.0.0.1 --port 9000 --drop-rate 0.02 --corrupt-rate 0.02
```

Erros por teclado:

```powershell
python sender.py .\arquivo_grande.bin 127.0.0.1 --port 9000 --interactive-errors
```

Durante a execucao com `--interactive-errors`:

- tecla `p`: perde o proximo pacote `DATA`.
- tecla `c`: corrompe o proximo pacote `DATA`.

Nos dois casos o receptor descarta o pacote sem enviar ACK valido. O transmissor entao espera o timeout e retransmite.

## Pontos para explicar no video

- O UDP nao garante entrega, ordem nem retransmissao; essas partes foram implementadas na aplicacao.
- O numero de sequencia identifica cada bloco de 1024 bytes.
- O ACK enviado pelo receptor informa o proximo numero de sequencia esperado.
- O checksum CRC32 detecta corrupcao no pacote.
- O transmissor mede RTT quando recebe ACK de pacotes nao retransmitidos.
- O RTO dinamico usa `SRTT + 4 * RTTVAR`, com limites minimo e maximo.
- Quando ocorre timeout, o RTO aumenta por backoff e o mesmo pacote e reenviado.
