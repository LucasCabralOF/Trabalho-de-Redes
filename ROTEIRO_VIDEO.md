# Roteiro do video - Trabalho de Redes UDP

Tempo sugerido: 6 a 9 minutos.

Apresentacao individual: Lucas Cabral.

## 1. Abertura e identificacao

Tempo: 20 a 40 segundos.

Fala sugerida:

> Ola, meu nome e Lucas Cabral.
> Este video apresenta o trabalho da disciplina de Redes. O objetivo foi implementar, em Python, uma transmissao de arquivo usando sockets UDP, mas adicionando na aplicacao mecanismos parecidos com os do TCP, como handshake, checksum, ACKs, timeout, medicao de RTT e retransmissao.

## 2. Ideia geral do trabalho

Tempo: 40 a 60 segundos.

Fala sugerida:

> O UDP, por padrao, nao garante entrega, nao garante ordem e nao faz retransmissao. Por isso, neste trabalho a confiabilidade foi implementada no proprio programa.
> Foram criados dois programas: `sender.py`, que e o transmissor, e `receiver.py`, que e o receptor. Tambem existe o arquivo `udp_common.py`, que tem as funcoes compartilhadas do protocolo, como criacao dos pacotes, leitura dos cabecalhos e calculo do checksum.
> A transferencia usa pacotes de dados com payload padrao de 1024 bytes, que e aproximadamente 1 kB.

Mostrar rapidamente os arquivos na pasta:

```powershell
dir
```

## 3. Explicacao do formato dos pacotes

Tempo: 1 minuto.

Arquivo para mostrar: `udp_common.py`.

Fala sugerida:

> O arquivo `udp_common.py` define o protocolo usado pelos dois programas.
> O cabecalho dos pacotes e definido em `HEADER_FORMAT`. Ele possui um identificador do protocolo, versao, tipo do pacote, tamanho do cabecalho, identificador da conexao, numero de sequencia, numero de ACK, tamanho do payload e checksum.
> Os tipos principais sao `SYN`, `SYN-ACK`, `ACK`, `DATA`, `FIN` e `FIN-ACK`.
> A funcao `build_packet` monta um pacote. Primeiro ela cria o cabecalho com checksum zero, calcula o CRC32 usando cabecalho e payload, e depois monta o cabecalho definitivo com o checksum correto.
> A funcao `parse_packet` faz o caminho contrario: le o cabecalho, confere tamanho, versao e magic number, recalcula o CRC32 e informa se o checksum esta correto.

Ponto importante para falar:

> O checksum detecta corrupcao no pacote. Quando o receptor percebe checksum invalido, ele descarta o pacote e nao envia ACK valido, fazendo o transmissor entrar em timeout e retransmitir.

## 4. Handshake inicial

Tempo: 1 minuto.

Arquivos para mostrar: `sender.py` e `receiver.py`.

Funcoes:

- `do_handshake`, no `sender.py`.
- `wait_for_handshake`, no `receiver.py`.

Fala sugerida:

> Antes de enviar o arquivo, o transmissor e o receptor fazem um handshake em tres etapas.
> Primeiro o transmissor envia um `SYN`. Esse pacote carrega metadados do arquivo, como nome, tamanho, tamanho dos blocos, quantidade total de blocos e SHA-256.
> O receptor recebe o `SYN`, valida o checksum e responde com `SYN-ACK`.
> O transmissor confirma com um `ACK` final. Depois disso, os dois lados consideram a conexao logica estabelecida e a transmissao dos dados comeca.

Mostrar no codigo:

- No `sender.py`, a funcao `do_handshake`.
- No `receiver.py`, a funcao `wait_for_handshake`.

Fala complementar:

> Mesmo usando UDP, que nao tem conexao, criamos uma conexao logica atraves do `conn_id`, que identifica aquela transferencia.

## 5. Envio dos dados e ACKs

Tempo: 1 a 2 minutos.

Arquivos para mostrar: `sender.py` e `receiver.py`.

Funcoes:

- `send_file`, no `sender.py`.
- `receive_file`, no `receiver.py`.

Fala sugerida:

> A transmissao dos dados usa uma estrategia do tipo stop-and-wait: o transmissor envia um pacote `DATA` e espera o ACK correspondente antes de enviar o proximo.
> Cada pacote `DATA` tem um numero de sequencia. O primeiro bloco usa sequencia zero, o segundo sequencia um, e assim por diante.
> O receptor mantem uma variavel chamada `expected_seq`, que representa o proximo pacote esperado.
> Se chega o pacote correto, o receptor grava o payload no arquivo, atualiza o SHA-256, incrementa `expected_seq` e envia um ACK cumulativo.
> O ACK informa o proximo numero de sequencia esperado. Por exemplo, depois de receber corretamente o pacote de sequencia 10, o receptor envia ACK 11.

Ponto para explicar duplicatas:

> Se o receptor recebe um pacote duplicado, ele nao grava de novo. Ele apenas reenvia o ACK atual. Isso evita duplicar dados no arquivo final.

Ponto para explicar fora de ordem:

> Como esta implementacao usa stop-and-wait, normalmente nao chegam muitos pacotes fora de ordem. Mesmo assim, se chegar um pacote com sequencia maior do que a esperada, o receptor nao grava e responde com o ACK do ultimo ponto correto.

## 6. Timer, timeout e RTT dinamico

Tempo: 1 a 2 minutos.

Arquivo para mostrar: `sender.py`.

Classe:

- `RetransmissionTimer`.

Fala sugerida:

> O transmissor usa um timer para cada pacote enviado. Se o ACK nao chegar dentro do tempo limite, ocorre timeout e o mesmo pacote e retransmitido.
> Para conseguir a parte mais completa do trabalho, o valor do timeout nao e fixo. Ele e calculado dinamicamente a partir de medicoes de RTT.
> RTT significa round-trip time, ou seja, o tempo entre enviar um pacote e receber o ACK correspondente.
> A classe `RetransmissionTimer` guarda o `SRTT`, que e o RTT suavizado, e o `RTTVAR`, que e a variacao do RTT.
> A formula usada para o RTO e baseada na ideia do TCP: `RTO = SRTT + 4 * RTTVAR`, com limites minimo e maximo.
> Quando ocorre timeout, o transmissor aplica backoff, dobrando o RTO ate um limite maximo. Isso evita ficar retransmitindo agressivamente quando a rede esta ruim.

Ponto tecnico importante:

> O codigo so atualiza a estimativa de RTT quando o pacote nao foi retransmitido. Isso evita medir um RTT ambiguo, porque depois de uma retransmissao nao da para saber se o ACK veio do envio original ou do reenvio.

## 7. Simulacao de erros

Tempo: 1 minuto.

Arquivo para mostrar: `sender.py`.

Classe:

- `ErrorSimulator`.

Fala sugerida:

> Como em uma rede local os erros dificilmente aparecem durante a demonstracao, o transmissor consegue simular perda e corrupcao de pacotes.
> Existem duas formas. A primeira e por probabilidade, usando os parametros `--drop-rate` e `--corrupt-rate`.
> A segunda e por teclado, usando `--interactive-errors`. Nesse modo, a tecla `p` faz o proximo pacote ser perdido e a tecla `c` faz o proximo pacote ser enviado com checksum errado.
> Quando um pacote e perdido, ele simplesmente nao e enviado pelo socket. Quando e corrompido, o programa altera um byte do datagrama depois de calcular o checksum.
> O receptor detecta o checksum invalido e descarta o pacote. Como nao vem ACK valido, o transmissor espera o timeout e reenvia.

## 8. Encerramento da transferencia

Tempo: 30 a 45 segundos.

Arquivos para mostrar: `sender.py` e `receiver.py`.

Funcoes:

- `finish_transfer`, no `sender.py`.
- parte final de `receive_file`, no `receiver.py`.

Fala sugerida:

> Depois que todos os blocos do arquivo sao enviados e confirmados, o transmissor envia um pacote `FIN`.
> O receptor responde com `FIN-ACK`, indicando que recebeu todos os dados e que a transferencia pode ser encerrada.
> No final, o receptor compara o total de bytes recebidos com o tamanho informado no inicio e tambem calcula o SHA-256 do arquivo recebido. Se o hash bater com o hash enviado no `SYN`, a integridade final esta confirmada.

## 9. Demonstracao no terminal

Tempo: 1 a 2 minutos.

Criar um arquivo de teste de 30 MB:

```powershell
fsutil file createnew arquivo_grande.bin 31457280
```

Terminal 1, iniciar receptor:

```powershell
python receiver.py --port 9000 --output-dir received
```

Terminal 2, enviar sem erro simulado:

```powershell
python sender.py .\arquivo_grande.bin 127.0.0.1 --port 9000
```

Fala durante essa parte:

> Aqui o receptor fica aguardando o `SYN`.
> Agora o transmissor calcula o SHA-256, faz o handshake e comeca a enviar os pacotes `DATA`.
> Na tela podemos ver a quantidade de blocos enviados, a porcentagem, a taxa de transferencia e o RTO atual.
> No receptor podemos ver os blocos recebidos e, no final, a mensagem de integridade confirmada.

Depois, repetir com erro simulado:

```powershell
python receiver.py --port 9000 --output-dir received
```

Em outro terminal:

```powershell
python sender.py .\arquivo_grande.bin 127.0.0.1 --port 9000 --drop-rate 0.02 --corrupt-rate 0.02
```

Fala durante a simulacao:

> Agora estou usando uma taxa de perda e corrupcao de 2%.
> Quando aparece uma mensagem de simulacao, o pacote foi perdido ou corrompido artificialmente.
> Em seguida aparece o timeout no transmissor e a retransmissao do mesmo numero de sequencia.
> No caso de corrupcao, o receptor mostra que o checksum estava invalido e descarta o pacote.
> Mesmo com esses erros, o arquivo final e recebido corretamente porque o protocolo retransmite os pacotes necessarios.

## 10. Fechamento

Tempo: 20 a 30 segundos.

Fala sugerida:

> Com isso, o trabalho atende aos requisitos principais: usa sockets UDP em Python, implementa handshake, pacotes de aproximadamente 1 kB, cabecalho com numero de sequencia e checksum, ACKs, timer, timeout e retransmissao.
> Tambem foram implementados RTT dinamico e simulacao de erros, que eram requisitos para a nota completa.
> A demonstracao mostra que, mesmo usando UDP, a aplicacao consegue entregar o arquivo com integridade atraves desses mecanismos.

## Checklist para nao esquecer no video

- Falar seu nome completo no inicio: Lucas Cabral.
- Mostrar os dois programas rodando.
- Mostrar uma execucao normal.
- Mostrar uma execucao com perda ou corrupcao.
- Falar explicitamente que o timeout e calculado com RTT dinamico.
- Falar explicitamente que o checksum e CRC32.
- Mostrar que o arquivo recebido tem integridade confirmada.
