document
    .getElementById("btnEscolherPasta")
    .onclick=escolherPasta;

let grupos = [];
let grupoAtual = 0;

const painel = document.getElementById("painelImagens");

const btnAnalisar = document.getElementById("btnAnalisar");
const btnAnterior = document.getElementById("btnAnterior");
const btnProximo = document.getElementById("btnProximo");
const btnDesfazer=document.getElementById("btnDesfazer");

const modal = document.getElementById("modalImagem");
const modalImg = document.getElementById("imagemGrande");
const fecharModal = document.getElementById("fecharModal");

btnAnalisar.onclick = analisar;
btnAnterior.onclick = anterior;
btnProximo.onclick = proximo;
btnDesfazer.onclick=desfazer;

fecharModal.onclick = () => {
    modal.style.display = "none";
};

modal.onclick = e => {
    if (e.target === modal)
        modal.style.display = "none";
};

async function analisar(){

    const pasta=document.getElementById("pasta").value.trim();

    if(!pasta){
        alert("Informe a pasta.");
        return;
    }

    const threshold=parseFloat(
        document.getElementById("threshold").value
    );

    btnAnalisar.disabled=true;
    btnAnalisar.innerHTML="Analisando...";

    document.getElementById("lblStatus").innerHTML="Calculando embeddings...";

    try{

        const response=await fetch("/api/analisar",{

            method:"POST",

            headers:{
                "Content-Type":"application/json"
            },

            body:JSON.stringify({
                pasta,
                threshold
            })

        });

        grupos=await response.json();

        grupoAtual=0;

        atualizarEstatisticas();

        mostrarGrupo();

    }
    catch(e){

        alert(e);

    }

    btnAnalisar.disabled=false;
    btnAnalisar.innerHTML="🔍 Iniciar análise";

}

function atualizarEstatisticas(){

    document.getElementById("totalGrupos").innerHTML=grupos.length;

    let total=0;

    grupos.forEach(g=>{

        total+=g.imagens.length;

    });

    document.getElementById("totalImagens").innerHTML=total;

}

function mostrarGrupo(){

    if(grupos.length===0){

        painel.innerHTML="<div class='empty'>Nenhum grupo encontrado.</div>";

        return;

    }

    let grupo=grupos[grupoAtual];

    document.getElementById("grupoAtual").innerHTML=
        (grupoAtual+1)+" / "+grupos.length;

    document.getElementById("tituloGrupo").innerHTML=
        "Grupo "+(grupoAtual+1);

    document.getElementById("lblStatus").innerHTML=
        "Analisando grupo "+(grupoAtual+1);

    document.getElementById("progress").value=
        ((grupoAtual+1)/grupos.length)*100;

    let html="";

    grupo.imagens.forEach(img=>{

        html+=`

        <div class="image-card">

            <img
                src="/api/imagem?arquivo=${encodeURIComponent(img.caminho)}"
                onclick="visualizar('${encodeURIComponent(img.caminho)}')">

            <div class="image-body">

                <div class="image-title">

                    ${img.arquivo}

                </div>

                <div class="meta">

                    ${img.largura} x ${img.altura}

                </div>

                <div class="meta">

                    ${img.megapixels} MP

                </div>

                <div class="meta">

                    ${img.kb} KB

                </div>

                <div class="meta">

                    ${img.acao==="manter"
                        ?'<span class="badge keep">MELHOR</span>'
                        :'<span class="badge remove">REMOVER</span>'}

                </div>

                <div class="actions">

                    <button
                        class="keep"
                        onclick="manter('${encodeURIComponent(img.caminho)}')">

                        ✔ Manter

                    </button>

                    <button
                        class="remove"
                        onclick="remover('${encodeURIComponent(img.caminho)}')">

                        🗑 Remover

                    </button>

                </div>

            </div>

        </div>

        `;

    });

    painel.innerHTML=html;

}

function visualizar(caminho){

    modal.style.display="flex";

    modalImg.src="/api/imagem?arquivo="+caminho;

}

function anterior(){

    if(grupoAtual===0)
        return;

    grupoAtual--;

    mostrarGrupo();

}

function proximo(){

    if(grupoAtual>=grupos.length-1)
        return;

    grupoAtual++;

    mostrarGrupo();

}

async function manter(caminho){

    caminho=decodeURIComponent(caminho);

    let grupo=grupos[grupoAtual];

    grupo.imagens.forEach(i=>{

        if(i.caminho===caminho)

            i.acao="manter";

        else

            i.acao="remover";

    });

    mostrarGrupo();

}

async function remover(caminho){

    caminho = decodeURIComponent(caminho);

    if(!confirm("Mover imagem para a lixeira?"))
        return;

    const response = await fetch("/api/remover",{

        method:"POST",

        headers:{
            "Content-Type":"application/json"
        },

        body:JSON.stringify({

            arquivo:caminho

        })

    });

    const json = await response.json();

    if(!json.success){

        alert("Erro ao remover.");

        return;

    }

    let grupo = grupos[grupoAtual];

    grupo.imagens = grupo.imagens.filter(

        i=>i.caminho!==caminho

    );

    if(grupo.imagens.length<=1){

        grupos.splice(grupoAtual,1);

        if(grupoAtual>=grupos.length)

            grupoAtual=Math.max(0,grupos.length-1);

        atualizarEstatisticas();

    }

    mostrarGrupo();

}

async function desfazer(){

    const response=await fetch("/api/desfazer",{

        method:"POST"

    });

    const json=await response.json();

    if(json.success){

        alert("Última remoção desfeita.");

    }

}

async function escolherPasta(){

    const response=await fetch("/api/escolher-pasta");

    const json=await response.json();

    if(json.pasta){

        document.getElementById("pasta").value=json.pasta;

    }

}

painel.addEventListener("wheel",function(e){

    if(Math.abs(e.deltaY)>Math.abs(e.deltaX)){

        e.preventDefault();

        painel.scrollLeft+=e.deltaY;

    }

},{passive:false});

document.addEventListener("keydown",e=>{

    if(e.key==="ArrowRight")
        proximo();

    if(e.key==="ArrowLeft")
        anterior();

    if(e.key==="Escape")
        modal.style.display="none";

});