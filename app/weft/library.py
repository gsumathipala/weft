"""Built-in process templates (nf-core style) for common bioinformatics tools.

Templates are written as Nextflow source and parsed with the same parser used to
import user code, so what you see in the library is exactly what is generated.
Container tags were checked against quay.io/biocontainers in December 2026.
"""
from __future__ import annotations

import copy

from .nfparse import parse_processes

PREFIX = 'def args = task.ext.args ?: \'\'\n    def prefix = task.ext.prefix ?: "${meta.id}"'


def V(name: str, cmd: str) -> str:
    return (f'cat <<-END_VERSIONS > versions.yml\n    "${{task.process}}":\n'
            f"        {name}: \\$({cmd} 2>&1 | grep -oE '[0-9]+([.][0-9]+)+' | head -n1)\n"
            f"    END_VERSIONS")


def VS(name: str) -> str:
    return (f'cat <<-END_VERSIONS > versions.yml\n    "${{task.process}}":\n'
            f"        {name}: stub\n    END_VERSIONS")


# (category, tool package, tag, homepage, description, source)
T = []


def add(category, package, tag, homepage, description, source):
    T.append((category, package, tag, homepage, description, source))


# ----------------------------------------------------------------------------
# QC

add("Quality control", "fastqc", "0.12.1--hdfd78af_0", "https://www.bioinformatics.babraham.ac.uk/projects/fastqc/",
    "Read quality control report for short or long reads.", rf'''
process FASTQC {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(reads)

    output:
    tuple val(meta), path("*.html"), emit: html
    tuple val(meta), path("*.zip"), emit: zip
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: ''
    """
    fastqc $args --threads $task.cpus $reads

    {V("fastqc", "fastqc --version")}
    """

    stub:
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    touch ${{prefix}}_fastqc.html ${{prefix}}_fastqc.zip
    {VS("fastqc")}
    """
}}''')

add("Quality control", "fastp", "1.4.0--h43da1c4_0", "https://github.com/OpenGene/fastp",
    "Adapter and quality trimming of short reads with an HTML/JSON QC report.", rf'''
process FASTP {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(reads)

    output:
    tuple val(meta), path("*.fastp.fastq.gz"), emit: reads
    tuple val(meta), path("*.json"), emit: json
    tuple val(meta), path("*.html"), emit: html
    tuple val(meta), path("*.log"), emit: log
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    def io = meta.single_end ? "--in1 ${{reads[0]}} --out1 ${{prefix}}.fastp.fastq.gz" : "--in1 ${{reads[0]}} --in2 ${{reads[1]}} --out1 ${{prefix}}_1.fastp.fastq.gz --out2 ${{prefix}}_2.fastp.fastq.gz --detect_adapter_for_pe"
    """
    fastp \\
        $io \\
        --json ${{prefix}}.fastp.json \\
        --html ${{prefix}}.fastp.html \\
        --thread $task.cpus \\
        $args \\
        2> >(tee ${{prefix}}.fastp.log >&2)

    {V("fastp", "fastp --version")}
    """

    stub:
    def outs = meta.single_end ? "${{prefix}}.fastp.fastq.gz" : "${{prefix}}_1.fastp.fastq.gz ${{prefix}}_2.fastp.fastq.gz"
    """
    for f in $outs; do echo "" | gzip > \$f; done
    touch ${{prefix}}.fastp.json ${{prefix}}.fastp.html ${{prefix}}.fastp.log
    {VS("fastp")}
    """
}}''')

add("Quality control", "multiqc", "1.35--pyhdfd78af_0", "https://seqera.io/multiqc/",
    "Aggregates QC results from many tools and samples into one report.", rf'''
process MULTIQC {{
    label 'process_single'

    input:
    path(multiqc_files, stageAs: "?/*")

    output:
    path "*multiqc_report.html", emit: report
    path "*_data", emit: data
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: ''
    """
    multiqc --force $args .

    {V("multiqc", "multiqc --version")}
    """

    stub:
    """
    mkdir multiqc_data
    touch multiqc_report.html
    {VS("multiqc")}
    """
}}''')

add("Quality control", "nanoplot", "1.48.0--pyhdfd78af_0", "https://github.com/wdecoster/NanoPlot",
    "Plots and statistics for long-read (ONT/PacBio) data.", rf'''
process NANOPLOT {{
    tag "$meta.id"
    label 'process_low'

    input:
    tuple val(meta), path(ontfile)

    output:
    tuple val(meta), path("*.html"), emit: html
    tuple val(meta), path("*.txt"), emit: txt
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    NanoPlot $args -t $task.cpus --prefix ${{prefix}}_ --fastq $ontfile

    {V("nanoplot", "NanoPlot --version")}
    """

    stub:
    """
    touch ${{prefix}}_NanoPlot-report.html ${{prefix}}_NanoStats.txt
    {VS("nanoplot")}
    """
}}''')

add("Quality control", "chopper", "0.15.0--h7f49ad2_0", "https://github.com/wdecoster/chopper",
    "Quality and length filtering of long reads.", rf'''
process CHOPPER {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(fastq)

    output:
    tuple val(meta), path("*.filtered.fastq.gz"), emit: fastq
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    zcat -f $fastq | chopper $args --threads $task.cpus | gzip > ${{prefix}}.filtered.fastq.gz

    {V("chopper", "chopper --version")}
    """

    stub:
    """
    echo "" | gzip > ${{prefix}}.filtered.fastq.gz
    {VS("chopper")}
    """
}}''')

add("Quality control", "seqkit", "2.14.0--hb192632_0", "https://bioinf.shenwei.me/seqkit/",
    "Summary statistics for FASTA/FASTQ files.", rf'''
process SEQKIT_STATS {{
    tag "$meta.id"
    label 'process_single'

    input:
    tuple val(meta), path(reads)

    output:
    tuple val(meta), path("*.tsv"), emit: stats
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '--all'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    seqkit stats --tabular --threads $task.cpus $args $reads > ${{prefix}}.seqkit_stats.tsv

    {V("seqkit", "seqkit version")}
    """

    stub:
    """
    touch ${{prefix}}.seqkit_stats.tsv
    {VS("seqkit")}
    """
}}''')

# ----------------------------------------------------------------------------
# alignment

add("Alignment", "bwa", "0.7.19--h577a1d6_0", "https://github.com/lh3/bwa",
    "Builds a BWA index for a reference FASTA.", rf'''
process BWA_INDEX {{
    tag "$fasta"
    label 'process_single'

    input:
    path fasta

    output:
    path "bwa", emit: index
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: ''
    """
    mkdir bwa
    bwa index $args -p bwa/${{fasta.baseName}} $fasta

    {V("bwa", "bwa")}
    """

    stub:
    """
    mkdir bwa
    touch bwa/genome.amb bwa/genome.ann bwa/genome.bwt bwa/genome.pac bwa/genome.sa
    {VS("bwa")}
    """
}}''')

add("Alignment", "bwa", "0.7.19--h577a1d6_0", "https://github.com/lh3/bwa",
    "Aligns short reads with BWA-MEM (SAM output; sort with SAMTOOLS_SORT).", rf'''
process BWA_MEM {{
    tag "$meta.id"
    label 'process_high'

    input:
    tuple val(meta), path(reads)
    path index

    output:
    tuple val(meta), path("*.sam"), emit: sam
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    INDEX=\$(find -L ./ -name "*.amb" | sed 's/[.]amb\$//')
    bwa mem $args -t $task.cpus -R "@RG\\tID:${{meta.id}}\\tSM:${{meta.id}}" \$INDEX $reads > ${{prefix}}.sam

    {V("bwa", "bwa")}
    """

    stub:
    """
    touch ${{prefix}}.sam
    {VS("bwa")}
    """
}}''')

add("Alignment", "minimap2", "2.31--h118bc1c_0", "https://github.com/lh3/minimap2",
    "Aligns long or short reads to a reference (set the preset with ext.args, e.g. -x map-ont).", rf'''
process MINIMAP2_ALIGN {{
    tag "$meta.id"
    label 'process_high'

    input:
    tuple val(meta), path(reads)
    path reference

    output:
    tuple val(meta), path("*.sam"), emit: sam
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '-x map-ont'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    minimap2 $args -t $task.cpus -a $reference $reads > ${{prefix}}.sam

    {V("minimap2", "minimap2 --version")}
    """

    stub:
    """
    touch ${{prefix}}.sam
    {VS("minimap2")}
    """
}}''')

add("Alignment", "samtools", "1.25--h9dcdb79_0", "http://www.htslib.org/",
    "Sorts SAM/BAM alignments into a coordinate-sorted BAM.", rf'''
process SAMTOOLS_SORT {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(input)

    output:
    tuple val(meta), path("*.sorted.bam"), emit: bam
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    samtools sort $args -@ $task.cpus -o ${{prefix}}.sorted.bam $input

    {V("samtools", "samtools --version")}
    """

    stub:
    """
    touch ${{prefix}}.sorted.bam
    {VS("samtools")}
    """
}}''')

add("Alignment", "samtools", "1.25--h9dcdb79_0", "http://www.htslib.org/",
    "Indexes a coordinate-sorted BAM (.bai). Join with the BAM by meta for downstream tools.", rf'''
process SAMTOOLS_INDEX {{
    tag "$meta.id"
    label 'process_low'

    input:
    tuple val(meta), path(bam)

    output:
    tuple val(meta), path("*.bai"), emit: bai
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: ''
    """
    samtools index $args -@ $task.cpus $bam

    {V("samtools", "samtools --version")}
    """

    stub:
    """
    touch ${{bam}}.bai
    {VS("samtools")}
    """
}}''')

add("Alignment", "samtools", "1.25--h9dcdb79_0", "http://www.htslib.org/",
    "Alignment statistics (samtools flagstat).", rf'''
process SAMTOOLS_FLAGSTAT {{
    tag "$meta.id"
    label 'process_single'

    input:
    tuple val(meta), path(bam)

    output:
    tuple val(meta), path("*.flagstat"), emit: flagstat
    path "versions.yml", emit: versions

    script:
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    samtools flagstat -@ $task.cpus $bam > ${{prefix}}.flagstat

    {V("samtools", "samtools --version")}
    """

    stub:
    """
    touch ${{prefix}}.flagstat
    {VS("samtools")}
    """
}}''')

add("Alignment", "samtools", "1.25--h9dcdb79_0", "http://www.htslib.org/",
    "Per-position read depth.", rf'''
process SAMTOOLS_DEPTH {{
    tag "$meta.id"
    label 'process_low'

    input:
    tuple val(meta), path(bam)

    output:
    tuple val(meta), path("*.depth.tsv"), emit: depth
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    samtools depth -a $args $bam > ${{prefix}}.depth.tsv

    {V("samtools", "samtools --version")}
    """

    stub:
    """
    touch ${{prefix}}.depth.tsv
    {VS("samtools")}
    """
}}''')

add("Alignment", "bowtie2", "2.5.5--ha27dd3b_0", "https://github.com/BenLangmead/bowtie2",
    "Builds a Bowtie2 index.", rf'''
process BOWTIE2_BUILD {{
    tag "$fasta"
    label 'process_high'

    input:
    path fasta

    output:
    path "bowtie2", emit: index
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: ''
    """
    mkdir bowtie2
    bowtie2-build $args --threads $task.cpus $fasta bowtie2/${{fasta.baseName}}

    {V("bowtie2", "bowtie2 --version")}
    """

    stub:
    """
    mkdir bowtie2
    touch bowtie2/genome.1.bt2
    {VS("bowtie2")}
    """
}}''')

# ----------------------------------------------------------------------------
# variants and consensus

add("Variants & consensus", "bcftools", "1.25--h118bc1c_0", "http://www.htslib.org/",
    "Calls SNVs/indels with bcftools mpileup | call.", rf'''
process BCFTOOLS_CALL {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(bam)
    path fasta

    output:
    tuple val(meta), path("*.vcf.gz"), emit: vcf
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '-mv'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    bcftools mpileup --threads $task.cpus -Ou -f $fasta $bam \\
        | bcftools call $args --threads $task.cpus -Oz -o ${{prefix}}.vcf.gz

    {V("bcftools", "bcftools --version")}
    """

    stub:
    """
    echo "" | gzip > ${{prefix}}.vcf.gz
    {VS("bcftools")}
    """
}}''')

add("Variants & consensus", "ivar", "1.4.4--h077b44d_0", "https://andersen-lab.github.io/ivar/html/",
    "Trims amplicon primers from aligned reads (needs BAM + BAI and a primer BED).", rf'''
process IVAR_TRIM {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(bam), path(bai)
    path bed

    output:
    tuple val(meta), path("*.trim.bam"), emit: bam
    tuple val(meta), path("*.ivar.log"), emit: log
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '-e'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    ivar trim $args -i $bam -b $bed -p ${{prefix}}.trim > ${{prefix}}.ivar.log

    {V("ivar", "ivar version")}
    """

    stub:
    """
    touch ${{prefix}}.trim.bam ${{prefix}}.ivar.log
    {VS("ivar")}
    """
}}''')

add("Variants & consensus", "ivar", "1.4.4--h077b44d_0", "https://andersen-lab.github.io/ivar/html/",
    "Builds a consensus sequence from aligned reads (viral genomes).", rf'''
process IVAR_CONSENSUS {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(bam)
    path fasta

    output:
    tuple val(meta), path("*.fa"), emit: fasta
    tuple val(meta), path("*.qual.txt"), emit: qual
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '-t 0.75 -q 20 -m 10 -n N'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    samtools mpileup --reference $fasta -aa -A -d 0 -Q 0 $bam \\
        | ivar consensus $args -p ${{prefix}}

    {V("ivar", "ivar version")}
    """

    stub:
    """
    touch ${{prefix}}.fa ${{prefix}}.qual.txt
    {VS("ivar")}
    """
}}''')

# ----------------------------------------------------------------------------
# assembly

add("Assembly", "spades", "4.3.0--hde4eca7_0", "https://github.com/ablab/spades",
    "De novo assembly of short reads (isolate, meta, rna or plasmid modes via ext.args).", rf'''
process SPADES {{
    tag "$meta.id"
    label 'process_high'

    input:
    tuple val(meta), path(reads)

    output:
    tuple val(meta), path("*.contigs.fa.gz"), emit: contigs
    tuple val(meta), path("*.spades.log"), emit: log
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '--isolate'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    def mem = task.memory ? task.memory.toGiga() : 8
    def input = meta.single_end ? "-s ${{reads[0]}}" : "-1 ${{reads[0]}} -2 ${{reads[1]}}"
    """
    spades.py $args --threads $task.cpus --memory $mem $input -o ./
    mv contigs.fasta ${{prefix}}.contigs.fa
    gzip -n ${{prefix}}.contigs.fa
    mv spades.log ${{prefix}}.spades.log

    {V("spades", "spades.py --version")}
    """

    stub:
    """
    echo "" | gzip > ${{prefix}}.contigs.fa.gz
    touch ${{prefix}}.spades.log
    {VS("spades")}
    """
}}''')

add("Assembly", "flye", "2.9.7--py312h734f728_0", "https://github.com/mikolmogorov/Flye",
    "De novo assembly of long reads (set the read type with ext.mode, default --nano-hq).", rf'''
process FLYE {{
    tag "$meta.id"
    label 'process_high'

    input:
    tuple val(meta), path(reads)

    output:
    tuple val(meta), path("*.assembly.fasta.gz"), emit: fasta
    tuple val(meta), path("*.assembly_info.txt"), emit: info
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    def mode = task.ext.mode ?: '--nano-hq'
    """
    flye $mode $reads --out-dir . --threads $task.cpus $args
    mv assembly.fasta ${{prefix}}.assembly.fasta
    gzip -n ${{prefix}}.assembly.fasta
    mv assembly_info.txt ${{prefix}}.assembly_info.txt

    {V("flye", "flye --version")}
    """

    stub:
    """
    echo "" | gzip > ${{prefix}}.assembly.fasta.gz
    touch ${{prefix}}.assembly_info.txt
    {VS("flye")}
    """
}}''')

add("Assembly", "megahit", "1.2.9--h2e03b76_1", "https://github.com/voutcn/megahit",
    "Memory-efficient assembly of metagenomes or large genomes from short reads.", rf'''
process MEGAHIT {{
    tag "$meta.id"
    label 'process_high'

    input:
    tuple val(meta), path(reads)

    output:
    tuple val(meta), path("*.contigs.fa.gz"), emit: contigs
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    def input = meta.single_end ? "-r ${{reads[0]}}" : "-1 ${{reads[0]}} -2 ${{reads[1]}}"
    """
    megahit $input -t $task.cpus $args --out-prefix $prefix -o megahit_out
    gzip -c megahit_out/${{prefix}}.contigs.fa > ${{prefix}}.contigs.fa.gz

    {V("megahit", "megahit --version")}
    """

    stub:
    """
    echo "" | gzip > ${{prefix}}.contigs.fa.gz
    {VS("megahit")}
    """
}}''')

add("Assembly", "quast", "5.3.0--py39pl5321heaaa4ec_0", "https://github.com/ablab/quast",
    "Assembly quality assessment (N50, misassemblies, ...).", rf'''
process QUAST {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(consensus)

    output:
    tuple val(meta), path("*_quast"), emit: results
    tuple val(meta), path("*.report.tsv"), emit: tsv
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    quast.py --output-dir ${{prefix}}_quast --threads $task.cpus $args $consensus
    cp ${{prefix}}_quast/report.tsv ${{prefix}}.report.tsv

    {V("quast", "quast.py --version")}
    """

    stub:
    """
    mkdir ${{prefix}}_quast
    touch ${{prefix}}.report.tsv
    {VS("quast")}
    """
}}''')

# ----------------------------------------------------------------------------
# taxonomy and typing

add("Taxonomy & typing", "kraken2", "2.17.2--pl5321h3be2455_0", "https://ccb.jhu.edu/software/kraken2/",
    "Taxonomic classification of reads against a Kraken2 database.", rf'''
process KRAKEN2 {{
    tag "$meta.id"
    label 'process_high'

    input:
    tuple val(meta), path(reads)
    path db

    output:
    tuple val(meta), path("*.kraken2.report.txt"), emit: report
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    def paired = meta.single_end ? "" : "--paired"
    """
    kraken2 --db $db --threads $task.cpus --report ${{prefix}}.kraken2.report.txt $paired $args $reads > /dev/null

    {V("kraken2", "kraken2 --version")}
    """

    stub:
    """
    touch ${{prefix}}.kraken2.report.txt
    {VS("kraken2")}
    """
}}''')

add("Taxonomy & typing", "bracken", "3.1--h9948957_0", "https://github.com/jenniferlu717/Bracken",
    "Re-estimates species abundance from a Kraken2 report.", rf'''
process BRACKEN {{
    tag "$meta.id"
    label 'process_low'

    input:
    tuple val(meta), path(report)
    path db

    output:
    tuple val(meta), path("*.bracken.tsv"), emit: tsv
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '-r 150 -l S'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    bracken -d $db -i $report -o ${{prefix}}.bracken.tsv $args

    {V("bracken", "bracken -v")}
    """

    stub:
    """
    touch ${{prefix}}.bracken.tsv
    {VS("bracken")}
    """
}}''')

add("Taxonomy & typing", "mlst", "2.35.0--hdfd78af_0", "https://github.com/tseemann/mlst",
    "Multi-locus sequence typing of bacterial assemblies (PubMLST schemes bundled).", rf'''
process MLST {{
    tag "$meta.id"
    label 'process_low'

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*.mlst.tsv"), emit: tsv
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    mlst $args --threads $task.cpus $fasta > ${{prefix}}.mlst.tsv

    {V("mlst", "mlst --version")}
    """

    stub:
    """
    touch ${{prefix}}.mlst.tsv
    {VS("mlst")}
    """
}}''')

add("Taxonomy & typing", "nextclade", "3.30.0--h9ee0642_0", "https://clades.nextstrain.org/",
    "Clade assignment, mutation calling and QC of viral genomes (needs a Nextclade dataset folder).", rf'''
process NEXTCLADE_RUN {{
    tag "$meta.id"
    label 'process_low'

    input:
    tuple val(meta), path(fasta)
    path dataset

    output:
    tuple val(meta), path("*.nextclade.tsv"), emit: tsv
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    nextclade run $args --jobs $task.cpus --input-dataset $dataset --output-tsv ${{prefix}}.nextclade.tsv $fasta

    {V("nextclade", "nextclade --version")}
    """

    stub:
    """
    touch ${{prefix}}.nextclade.tsv
    {VS("nextclade")}
    """
}}''')

# ----------------------------------------------------------------------------
# annotation and AMR

add("Annotation & AMR", "prokka", "1.15.6--pl5321hdfd78af_0", "https://github.com/tseemann/prokka",
    "Rapid annotation of prokaryotic (and viral) genomes.", rf'''
process PROKKA {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*/*.gff"), emit: gff
    tuple val(meta), path("*/*.gbk"), emit: gbk
    tuple val(meta), path("*/*.faa"), emit: faa
    tuple val(meta), path("*/*.txt"), emit: txt
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    if [[ $fasta == *.gz ]]; then gzip -dc $fasta > input.fa; else cp -L $fasta input.fa; fi
    prokka $args --cpus $task.cpus --prefix $prefix --outdir $prefix input.fa

    {V("prokka", "prokka --version")}
    """

    stub:
    """
    mkdir $prefix
    touch $prefix/${{prefix}}.gff $prefix/${{prefix}}.gbk $prefix/${{prefix}}.faa $prefix/${{prefix}}.txt
    {VS("prokka")}
    """
}}''')

add("Annotation & AMR", "abricate", "1.4.0--h05cac1d_0", "https://github.com/tseemann/abricate",
    "Screens assemblies for AMR and virulence genes (CARD, ResFinder, VFDB... bundled; choose with --db).",
    rf'''
process ABRICATE {{
    tag "$meta.id"
    label 'process_low'

    input:
    tuple val(meta), path(assembly)

    output:
    tuple val(meta), path("*.abricate.tsv"), emit: report
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '--db card'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    abricate $args --threads $task.cpus $assembly > ${{prefix}}.abricate.tsv

    {V("abricate", "abricate --version")}
    """

    stub:
    """
    touch ${{prefix}}.abricate.tsv
    {VS("abricate")}
    """
}}''')

add("Annotation & AMR", "ncbi-amrfinderplus", "4.2.7--hf69ffd2_0", "https://github.com/ncbi/amr",
    "NCBI AMRFinderPlus: AMR genes and point mutations (needs a database folder; amrfinder_update).", rf'''
process AMRFINDERPLUS {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(fasta)
    path db

    output:
    tuple val(meta), path("*.amrfinder.tsv"), emit: report
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    if [[ $fasta == *.gz ]]; then gzip -dc $fasta > input.fa; else cp -L $fasta input.fa; fi
    amrfinder -n input.fa --database $db --threads $task.cpus $args > ${{prefix}}.amrfinder.tsv

    {V("amrfinderplus", "amrfinder --version")}
    """

    stub:
    """
    touch ${{prefix}}.amrfinder.tsv
    {VS("amrfinderplus")}
    """
}}''')

# ----------------------------------------------------------------------------
# RNA-seq

add("RNA-seq", "salmon", "2.14.0--hfa8f182_0", "https://combine-lab.github.io/salmon/",
    "Builds a Salmon transcriptome index.", rf'''
process SALMON_INDEX {{
    tag "$transcriptome"
    label 'process_medium'

    input:
    path transcriptome

    output:
    path "salmon", emit: index
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: ''
    """
    salmon index --threads $task.cpus -t $transcriptome -i salmon $args

    {V("salmon", "salmon --version")}
    """

    stub:
    """
    mkdir salmon
    {VS("salmon")}
    """
}}''')

add("RNA-seq", "salmon", "2.14.0--hfa8f182_0", "https://combine-lab.github.io/salmon/",
    "Quantifies transcript abundance from reads.", rf'''
process SALMON_QUANT {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(reads)
    path index

    output:
    tuple val(meta), path("*.salmon"), emit: results
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '--validateMappings'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    def input = meta.single_end ? "-r ${{reads[0]}}" : "-1 ${{reads[0]}} -2 ${{reads[1]}}"
    """
    salmon quant --threads $task.cpus --libType A -i $index $input $args -o ${{prefix}}.salmon

    {V("salmon", "salmon --version")}
    """

    stub:
    """
    mkdir ${{prefix}}.salmon
    touch ${{prefix}}.salmon/quant.sf
    {VS("salmon")}
    """
}}''')

add("RNA-seq", "subread", "2.1.1--h577a1d6_0", "https://subread.sourceforge.net/",
    "Counts reads per gene (featureCounts).", rf'''
process FEATURECOUNTS {{
    tag "$meta.id"
    label 'process_medium'

    input:
    tuple val(meta), path(bam)
    path annotation

    output:
    tuple val(meta), path("*.featureCounts.tsv"), emit: counts
    tuple val(meta), path("*.featureCounts.tsv.summary"), emit: summary
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    def paired = meta.single_end ? "" : "-p --countReadPairs"
    """
    featureCounts $args $paired -T $task.cpus -a $annotation -o ${{prefix}}.featureCounts.tsv $bam

    {V("subread", "featureCounts -v")}
    """

    stub:
    """
    touch ${{prefix}}.featureCounts.tsv ${{prefix}}.featureCounts.tsv.summary
    {VS("subread")}
    """
}}''')

# ----------------------------------------------------------------------------
# phylogenetics

add("Phylogenetics", "mafft", "7.525--h031d066_0", "https://mafft.cbrc.jp/alignment/software/",
    "Multiple sequence alignment.", rf'''
process MAFFT {{
    tag "$meta.id"
    label 'process_high'

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*.aln.fasta"), emit: alignment
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '--auto'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    mafft --thread $task.cpus $args $fasta > ${{prefix}}.aln.fasta

    {V("mafft", "mafft --version")}
    """

    stub:
    """
    touch ${{prefix}}.aln.fasta
    {VS("mafft")}
    """
}}''')

add("Phylogenetics", "iqtree", "3.1.4--h8471819_0", "http://www.iqtree.org/",
    "Maximum-likelihood phylogeny with model selection and bootstraps.", rf'''
process IQTREE {{
    tag "$meta.id"
    label 'process_high'

    input:
    tuple val(meta), path(alignment)

    output:
    tuple val(meta), path("*.treefile"), emit: tree
    tuple val(meta), path("*.iqtree"), emit: report
    path "versions.yml", emit: versions

    script:
    def args = task.ext.args ?: '-m MFP -B 1000'
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    iqtree -s $alignment -T $task.cpus --prefix $prefix $args

    {V("iqtree", "iqtree --version")}
    """

    stub:
    """
    touch ${{prefix}}.treefile ${{prefix}}.iqtree
    {VS("iqtree")}
    """
}}''')

# ----------------------------------------------------------------------------
# utilities (generic containers)

GENERIC = [
    ("Utilities", "docker.io/library/ubuntu:24.04", "", "", "Concatenates multiple FASTQ files per sample (e.g. lanes).", rf'''
process CAT_FASTQ {{
    tag "$meta.id"
    label 'process_single'

    input:
    tuple val(meta), path(reads, stageAs: "input*/*")

    output:
    tuple val(meta), path("*.merged.fastq.gz"), emit: reads
    path "versions.yml", emit: versions

    script:
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    cat $reads > ${{prefix}}.merged.fastq.gz

    {V("cat", "cat --version")}
    """

    stub:
    """
    echo "" | gzip > ${{prefix}}.merged.fastq.gz
    {VS("cat")}
    """
}}'''),
    ("Utilities", "docker.io/library/python:3.12-slim", "conda-forge::python=3.12", "",
     "Runs a custom Python script on each sample. Put helper scripts in bin/ (Project files).", rf'''
process CUSTOM_PYTHON {{
    tag "$meta.id"
    label 'process_single'

    input:
    tuple val(meta), path(input_files)

    output:
    tuple val(meta), path("*.result.tsv"), emit: results
    path "versions.yml", emit: versions

    script:
    def prefix = task.ext.prefix ?: "${{meta.id}}"
    """
    #!/usr/bin/env python3
    import pathlib
    files = "${{input_files}}".split()
    with open("${{prefix}}.result.tsv", "w") as fh:
        fh.write("sample\\tfile\\tbytes\\n")
        for f in files:
            fh.write(f"${{meta.id}}\\t{{f}}\\t{{pathlib.Path(f).stat().st_size}}\\n")
    with open("versions.yml", "w") as fh:
        import platform
        fh.write('"${{task.process}}":\\n    python: ' + platform.python_version() + '\\n')
    """

    stub:
    """
    touch ${{prefix}}.result.tsv
    {VS("python")}
    """
}}'''),
    ("Utilities", "docker.io/rocker/r-ver:4.5", "conda-forge::r-base=4.5", "",
     "Runs a custom R script on collected inputs (e.g. a summary table or plots).", rf'''
process CUSTOM_R {{
    label 'process_single'

    input:
    path(tables, stageAs: "input/*")

    output:
    path "*.summary.tsv", emit: summary
    path "versions.yml", emit: versions

    script:
    def prefix = task.ext.prefix ?: "combined"
    """
    #!/usr/bin/env Rscript
    files <- list.files("input", full.names = TRUE)
    df <- data.frame(file = basename(files), bytes = file.size(files))
    write.table(df, "${{prefix}}.summary.tsv", sep = "\\t", quote = FALSE, row.names = FALSE)
    writeLines(c('"${{task.process}}":', paste0('    r-base: ', R.version[['major']], '.', R.version[['minor']])), "versions.yml")
    """

    stub:
    """
    touch ${{prefix}}.summary.tsv
    {VS("r-base")}
    """
}}'''),
    ("Utilities", "docker.io/library/ubuntu:24.04", "", "",
     "A blank process to start from: one sample in, one result out.", rf'''
process NEW_PROCESS {{
    tag "$meta.id"
    label 'process_single'

    input:
    tuple val(meta), path(input)

    output:
    tuple val(meta), path("*.out.txt"), emit: result
    path "versions.yml", emit: versions

    script:
    {PREFIX}
    """
    echo "Processing $input" > ${{prefix}}.out.txt

    cat <<-END_VERSIONS > versions.yml
    "${{task.process}}":
        bash: \$(echo \$BASH_VERSION)
    END_VERSIONS
    """

    stub:
    """
    touch ${{prefix}}.out.txt
    {VS("bash")}
    """
}}'''),
]

_CACHE = None


def templates() -> dict:
    """name -> ProcessDef (fresh copies are returned by get_template)."""
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    out = {}
    for category, package, tag, homepage, desc, src in T:
        for mod in parse_processes(src):
            mod.category = category
            mod.description = desc
            mod.container = f"biocontainers/{package}:{tag}"
            mod.container_singularity = f"https://depot.galaxyproject.org/singularity/{package}:{tag}"
            mod.conda = f"bioconda::{package}={tag.split('--')[0]}"
            mod.keywords = [package, category.lower()]
            mod.tools = [{"name": package, "description": desc, "homepage": homepage, "doi": "", "licence": ""}]
            mod.source = "local"
            out[mod.name] = mod
    for category, image, conda, _h, desc, src in GENERIC:
        for mod in parse_processes(src):
            mod.category = category
            mod.description = desc
            mod.container = image
            mod.conda = conda
            mod.keywords = [category.lower()]
            out[mod.name] = mod
    _CACHE = out
    return out


def get_template(name: str):
    from .model import new_id
    t = templates().get(name)
    if not t:
        return None
    m = copy.deepcopy(t)
    m.id = new_id("m")
    return m


def categories() -> dict:
    cats = {}
    for m in templates().values():
        cats.setdefault(m.category, []).append(m.name)
    return cats
