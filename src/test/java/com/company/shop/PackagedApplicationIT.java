package com.company.shop;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

import org.junit.jupiter.api.Test;

class PackagedApplicationIT {

    @Test
    void executableJar_shouldContainHibernateRuntimeAndMetamodelWithoutProcessorLibraries() throws IOException {
        String libraryDirectory = "BOOT-INF/lib/";
        try (ZipFile archive = new ZipFile(System.getProperty("packagedApplicationJar"))) {
            List<String> libraries = archive.stream()
                    .map(ZipEntry::getName)
                    .filter(name -> name.startsWith(libraryDirectory))
                    .map(name -> name.substring(libraryDirectory.length()))
                    .toList();

            assertThat(libraries)
                    .noneMatch(name -> name.startsWith("hibernate-processor-") || name.startsWith("jandex-"))
                    .anyMatch(name -> name.startsWith("hibernate-core-"))
                    .anyMatch(name -> name.startsWith("hibernate-models-"));
            assertThat(archive.getEntry("BOOT-INF/classes/com/company/shop/module/product/entity/Product_.class"))
                    .isNotNull();
        }
    }
}
